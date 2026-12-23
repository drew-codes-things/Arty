import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from imagegen import picture_settings, prompt_screen, readiness, server, setup_picture_check, vram  # noqa: E402
from imagegen import classifier  # noqa: E402
from imagegen.checks import CheckNotAnswering, CheckUnavailable  # noqa: E402
from imagegen.classifier import PictureClassifier, folder_sha256  # noqa: E402
from imagegen.errors import GpuOutOfMemory  # noqa: E402
from imagegen.generator import Busy, Generator, GpuNotFree  # noqa: E402
from imagegen.gpu_lock import GpuLock  # noqa: E402
from imagegen.model_folder import ModelNotUsable, inspect_model_folder  # noqa: E402
from imagegen.pipeline import LocalModel, render_arguments  # noqa: E402
from imagegen_fakes import FakeChecker, FakeJudge, wall_of  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"provider picture"
BRAIN_DIR = ROOT / "brain"
TEXT_TO_IMAGE = frozenset({"ExampleTextToImagePipeline", "OtherTextToImagePipeline"})
SETTINGS = picture_settings.PictureSettings(steps=4, guidance=0.0, min_side=512, max_side=768)
UNIT_FILE = ROOT / "services" / "arty-image.service"


def never_stops():
    return None


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def model_folder(root: Path, pipeline="ExampleTextToImagePipeline", denoiser="unet", sample_size=64, vae_blocks=4,
                 spacing="leading", distilled=None, fp16=True) -> Path:
    write_json(root / "model_index.json", {"_class_name": pipeline, "scheduler": ["diffusers", "SomeScheduler"]})
    write_json(root / "scheduler" / "scheduler_config.json", {"timestep_spacing": spacing})
    write_json(root / denoiser / "config.json", {"sample_size": sample_size, "time_cond_proj_dim": distilled})
    write_json(root / "vae" / "config.json", {"block_out_channels": [128] * vae_blocks})
    weights = "diffusion_pytorch_model.fp16.safetensors" if fp16 else "diffusion_pytorch_model.safetensors"
    (root / denoiser / weights).write_bytes(b"weights")
    return root


class FakeBackend:
    def __init__(self, events, free_mb=4000, needed_mb=1500, out_of_memory=False, broken=False):
        self.events, self.free_mb, self.needed_mb = events, free_mb, needed_mb
        self.out_of_memory, self.broken = out_of_memory, broken

    def needed_vram_mb(self):
        return self.needed_mb

    def free_vram_mb(self, timeout=None):
        self.events.append("free_vram_mb")
        self.read_timeout = timeout
        if isinstance(self.free_mb, Exception):
            raise self.free_mb
        return self.free_mb

    def peak_vram_mb(self):
        return 900

    def load(self):
        self.events.append("load")

    def fitted(self, prompt):
        return prompt

    def render(self, prompt, width, height, count, go_on):
        self.events.append(("render", prompt, width, height))
        if self.out_of_memory:
            raise GpuOutOfMemory("the image model needed more than its 1500 MB cap")
        if self.broken:
            raise RuntimeError("the pipeline broke")
        return [PNG]

    def free(self):
        self.events.append("free")


class ModelFolderDetectionTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)

    def test_a_folder_without_a_model_index_is_not_diffusers_format(self):
        (self.root / "weights.safetensors").write_bytes(b"x")
        with self.assertRaisesRegex(ModelNotUsable, "not diffusers format"):
            inspect_model_folder(self.root, TEXT_TO_IMAGE)

    def test_a_broken_model_index_is_not_diffusers_format(self):
        (self.root / "model_index.json").write_text("{not json")
        with self.assertRaisesRegex(ModelNotUsable, "not diffusers format"):
            inspect_model_folder(self.root, TEXT_TO_IMAGE)

    def test_a_missing_folder_is_named(self):
        with self.assertRaisesRegex(ModelNotUsable, "no model folder"):
            inspect_model_folder(self.root / "missing", TEXT_TO_IMAGE)

    def test_a_pipeline_that_does_not_make_pictures_from_text_is_refused(self):
        model_folder(self.root, pipeline="ExampleInpaintPipeline")
        with self.assertRaisesRegex(ModelNotUsable, "not a text-to-image model: its pipeline ExampleInpaintPipeline"):
            inspect_model_folder(self.root, TEXT_TO_IMAGE)

    def test_a_folder_without_safetensors_weights_is_refused(self):
        model_folder(self.root)
        for weights in self.root.rglob("*.safetensors"):
            weights.unlink()
        with self.assertRaisesRegex(ModelNotUsable, "safetensors"):
            inspect_model_folder(self.root, TEXT_TO_IMAGE)

    def test_the_pipeline_type_comes_from_the_folder(self):
        model_folder(self.root, pipeline="OtherTextToImagePipeline")
        self.assertEqual(inspect_model_folder(self.root, TEXT_TO_IMAGE).pipeline_class, "OtherTextToImagePipeline")

    def test_the_native_side_is_read_from_the_denoiser_and_vae_configs(self):
        found = inspect_model_folder(model_folder(self.root / "a", sample_size=64), TEXT_TO_IMAGE)
        self.assertEqual(found.native_side, 512)
        found = inspect_model_folder(model_folder(self.root / "b", denoiser="transformer", sample_size=128), TEXT_TO_IMAGE)
        self.assertEqual(found.native_side, 1024)

    def test_an_unreadable_native_side_falls_back_to_512(self):
        for sample_size in (None, "64", True, 1, 5000):
            with self.subTest(sample_size=sample_size):
                folder = model_folder(self.root / str(sample_size), sample_size=sample_size)
                self.assertEqual(inspect_model_folder(folder, TEXT_TO_IMAGE).native_side, 512)

    def test_trailing_timesteps_or_a_distilled_denoiser_mean_a_few_step_model(self):
        self.assertTrue(inspect_model_folder(model_folder(self.root / "a", spacing="trailing"), TEXT_TO_IMAGE).few_step)
        self.assertTrue(inspect_model_folder(model_folder(self.root / "b", distilled=256), TEXT_TO_IMAGE).few_step)
        self.assertFalse(inspect_model_folder(model_folder(self.root / "c"), TEXT_TO_IMAGE).few_step)

    def test_half_precision_weights_are_noticed(self):
        self.assertTrue(inspect_model_folder(model_folder(self.root / "a"), TEXT_TO_IMAGE).fp16_variant)
        self.assertFalse(inspect_model_folder(model_folder(self.root / "b", fp16=False), TEXT_TO_IMAGE).fp16_variant)


class PictureSettingsTests(unittest.TestCase):
    def test_few_step_models_get_few_steps_and_no_guidance(self):
        self.assertEqual(picture_settings.detected_defaults(512, few_step=True),
                         {"steps": 4, "guidance": 0.0, "min_side": 512, "max_side": 768})

    def test_full_models_get_full_steps_and_guidance(self):
        self.assertEqual(picture_settings.detected_defaults(1024, few_step=False),
                         {"steps": 25, "guidance": 7.0, "min_side": 1024, "max_side": 1536})

    def test_settings_override_the_detected_values_and_the_model_file_overrides_settings(self):
        detected = picture_settings.detected_defaults(512, few_step=True)
        environment = picture_settings.from_environment({"IMAGE_GEN_STEPS": "1", "IMAGE_GEN_GUIDANCE": "1.5"})
        with tempfile.TemporaryDirectory() as folder:
            write_json(Path(folder) / picture_settings.OVERRIDE_FILE, {"steps": 2, "max_side": 640})
            chosen = picture_settings.resolved(detected, environment, picture_settings.from_override_file(Path(folder)))
        self.assertEqual(chosen, picture_settings.PictureSettings(steps=2, guidance=1.5, min_side=512, max_side=640))

    def test_bad_steps_are_refused_with_a_clear_error(self):
        for given in ("0", "101", "abc", "2.5", "-1"):
            with self.subTest(given=given):
                with self.assertRaisesRegex(picture_settings.BadSetting, "IMAGE_GEN_STEPS must be a whole number from 1 to 100"):
                    picture_settings.from_environment({"IMAGE_GEN_STEPS": given})

    def test_bad_guidance_and_sides_are_refused(self):
        for environment in ({"IMAGE_GEN_GUIDANCE": "nan"}, {"IMAGE_GEN_GUIDANCE": "99"}, {"IMAGE_GEN_MIN_SIDE": "100"},
                            {"IMAGE_GEN_MAX_SIDE": "777"}):
            with self.subTest(environment=environment), self.assertRaises(picture_settings.BadSetting):
                picture_settings.from_environment(environment)

    def test_a_smallest_side_above_the_largest_is_refused(self):
        with self.assertRaisesRegex(picture_settings.BadSetting, "larger than the largest"):
            picture_settings.resolved(picture_settings.detected_defaults(512, True), {"min_side": 1024}, {})

    def test_the_model_file_must_be_an_object_with_known_keys(self):
        for text in ("[1, 2]", "{broken", json.dumps({"stepz": 3})):
            with self.subTest(text=text), tempfile.TemporaryDirectory() as folder:
                (Path(folder) / picture_settings.OVERRIDE_FILE).write_text(text)
                with self.assertRaises(picture_settings.BadSetting):
                    picture_settings.from_override_file(Path(folder))

    def test_guidance_is_only_passed_to_pipelines_that_take_it(self):
        class WithGuidance:
            def __call__(self, prompt, width, height, num_inference_steps, guidance_scale=5.0):
                return None

        class WithoutGuidance:
            def __call__(self, prompt, width, height, num_inference_steps):
                return None

        self.assertEqual(render_arguments(WithGuidance(), "a cat", 512, 768, 1, SETTINGS, never_stops)["guidance_scale"], 0.0)
        self.assertNotIn("guidance_scale", render_arguments(WithoutGuidance(), "a cat", 512, 768, 1, SETTINGS, never_stops))
        self.assertEqual(render_arguments(WithoutGuidance(), "a cat", 512, 768, 1, SETTINGS, never_stops)["num_inference_steps"], 4)


    def test_every_step_asks_whether_the_picture_is_still_wanted(self):
        class WithSteps:
            def __call__(self, prompt, width, height, num_inference_steps, callback_on_step_end=None):
                return None

        asked = []
        after_a_step = render_arguments(WithSteps(), "a cat", 512, 768, 1, SETTINGS, lambda: asked.append(1))["callback_on_step_end"]
        self.assertEqual(after_a_step(None, 0, 0, {"latents": 1}), {"latents": 1})
        self.assertEqual(asked, [1])


class ChosenBackendTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)

    def chosen(self, **environment):
        return server.chosen_backend(environment, pipeline_names=lambda: TEXT_TO_IMAGE)

    def test_nothing_set_says_what_to_set(self):
        backend = self.chosen()
        self.assertEqual(backend.kind, server.NO_BACKEND)
        self.assertEqual(backend.problem, server.NO_MODEL_SET)

    def test_a_folder_that_is_not_diffusers_format_is_reported_not_raised(self):
        backend = self.chosen(IMAGE_GEN_MODEL=str(self.root))
        self.assertIn("not diffusers format", backend.problem)

    def test_a_good_folder_gives_a_local_backend_with_settings_from_its_config(self):
        model_folder(self.root, spacing="trailing")
        backend = self.chosen(IMAGE_GEN_MODEL=str(self.root), IMAGE_GEN_STEPS="1")
        self.assertEqual((backend.kind, backend.problem), (server.LOCAL, ""))
        self.assertIsInstance(backend.model, LocalModel)
        self.assertEqual(backend.settings, picture_settings.PictureSettings(steps=1, guidance=0.0, min_side=512, max_side=768))

    def test_a_bad_setting_is_reported_not_raised(self):
        model_folder(self.root)
        self.assertIn("IMAGE_GEN_STEPS", self.chosen(IMAGE_GEN_MODEL=str(self.root), IMAGE_GEN_STEPS="lots").problem)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.lock = Path(self.scratch.name) / "gpu-lock"
        self.events = []

    def readiness(self, backend=None, checker=None, judge=None, retry_seconds=60):
        generator = Generator(GpuLock(self.lock), backend or FakeBackend(self.events),
                              wall=wall_of(checker or FakeChecker(self.events), judge=judge), clock=Clock())
        return readiness.Readiness(generator, 512, retry_seconds=retry_seconds)

    def test_a_working_model_passes_one_test_picture_through_the_picture_check(self):
        state = self.readiness()
        state.check_once()
        self.assertTrue(state.is_ready())
        renders = [event for event in self.events if isinstance(event, tuple)]
        self.assertEqual(renders, [("render", readiness.TEST_PROMPT, 512, 512)])
        self.assertEqual(self.events[-1], "check")
        self.assertEqual(state.measured, {"vram_peak_mb": 900})

    def test_without_a_picture_check_it_is_not_ready_and_the_card_is_not_touched(self):
        state = self.readiness(checker=FakeChecker(self.events, set_up=False))
        outcome = state.check_once()
        self.assertFalse(state.is_ready())
        self.assertFalse(outcome.try_again)
        self.assertTrue(state.reason.startswith("no picture check"))
        self.assertEqual(self.events, [])

    def test_a_test_picture_the_check_refuses_fails_the_model(self):
        state = self.readiness(checker=FakeChecker(self.events, verdict="unsafe"))
        state.check_once()
        self.assertEqual(state.reason, readiness.REFUSED_TEST_REASON)

    def test_the_test_picture_never_asks_the_main_model(self):
        judge, look = FakeJudge(CheckNotAnswering("the brain did not answer")), FakeChecker([], verdict="broken")
        look.asks_the_main_model = True
        for free_mb, is_ready in ((1200, False), (4000, True)):
            with self.subTest(free_mb=free_mb):
                generator = Generator(GpuLock(self.lock), FakeBackend(self.events, free_mb=free_mb),
                                      wall=wall_of(FakeChecker(self.events), look, judge=judge), clock=Clock())
                state = readiness.Readiness(generator, 512, retry_seconds=60)
                state.check_once()
                state.check_once()
                self.assertEqual(state.is_ready(), is_ready)
        self.assertEqual((judge.asked, look.checked), ([], []))

    def test_running_out_of_memory_under_the_cap_means_not_enough_vram_for_it(self):
        state = self.readiness(FakeBackend(self.events, out_of_memory=True))
        self.assertFalse(state.check_once().try_again)
        self.assertTrue(state.reason.startswith("not enough VRAM for it:"))

    def test_too_little_free_vram_beside_the_chat_model_is_reported_with_both_numbers_and_retried(self):
        state = self.readiness(FakeBackend(self.events, free_mb=1200, needed_mb=1500))
        outcome = state.check_once()
        self.assertTrue(outcome.try_again)
        self.assertIn("only 1200 MB", state.reason)
        self.assertIn("needs 2000 MB", state.reason)
        self.assertIn("checking again", state.reason)
        self.assertEqual(state.measured["vram_free_mb"], 1200)
        self.assertNotIn("load", self.events)

    def test_a_render_that_crashes_fails_the_test_picture(self):
        state = self.readiness(FakeBackend(self.events, broken=True))
        with self.assertLogs("imagegen", level="ERROR"):
            state.check_once()
        self.assertEqual(state.reason, "failed the test picture: RuntimeError")

    def test_a_reserved_card_is_checked_again_until_it_is_free(self):
        self.lock.write_text("training 1 2\n")
        state = self.readiness(retry_seconds=0.01)
        watcher = threading.Thread(target=state.check_until_settled, daemon=True)
        watcher.start()
        while "could not make the test picture yet" not in state.reason:
            watcher.join(0.01)
        self.lock.unlink()
        watcher.join(5)
        self.assertFalse(watcher.is_alive())
        self.assertTrue(state.is_ready())

    def test_a_setup_problem_is_never_checked_with_a_picture(self):
        state = readiness.Readiness(problem="not diffusers format: /models/x has no readable model_index.json")
        state.check_until_settled()
        self.assertFalse(state.is_ready())
        self.assertIn("not diffusers format", state.reason)


class VramRefusalTests(unittest.TestCase):
    def test_free_vram_is_read_with_nvidia_smi_without_a_cuda_context(self):
        calls = []

        def run(command, **options):
            calls.append(command)
            return SimpleNamespace(returncode=0, stdout="2808\n")

        self.assertEqual(vram.free_vram_mb(0, run=run), 2808)
        self.assertEqual(calls[0][0], "nvidia-smi")
        self.assertEqual(calls[0][-2:], ["-i", "0"])

    def test_a_bad_or_missing_reading_is_unknown(self):
        for answer in (SimpleNamespace(returncode=9, stdout=""), SimpleNamespace(returncode=0, stdout="N/A")):
            with self.subTest(answer=answer), self.assertRaises(vram.VramUnknown):
                vram.free_vram_mb(0, run=lambda command, **options: answer)

        def missing(command, **options):
            raise FileNotFoundError(command[0])

        with self.assertRaises(vram.NoNvidiaSmi):
            vram.free_vram_mb(0, run=missing)

    def test_the_nvidia_smi_timeout_is_passed_on(self):
        timeouts = []

        def run(command, **options):
            timeouts.append(options["timeout"])
            return SimpleNamespace(returncode=0, stdout="2808\n")

        vram.free_vram_mb(0, run=run)
        vram.free_vram_mb(0, run=run, timeout=2)
        self.assertEqual(timeouts, [vram.SMI_TIMEOUT_SECONDS, 2])

    def test_a_cached_reading_is_taken_once_per_window(self):
        clock = SimpleNamespace(now=0.0)
        read = mock.Mock(side_effect=[100, 200])
        reading = vram.CachedReading(read, seconds=30, clock=lambda: clock.now)
        self.assertEqual((reading.current(), reading.current()), (100, 100))
        clock.now = 29.9
        self.assertEqual(reading.current(), 100)
        clock.now = 30
        self.assertEqual(reading.current(), 200)
        self.assertEqual(read.call_count, 2)

    def test_the_local_model_reads_free_vram_without_importing_torch(self):
        found = SimpleNamespace(path=Path("/models/x"), fp16_variant=True)
        model = LocalModel(found, SETTINGS, read_free_vram=lambda index, timeout: 3333)
        with mock.patch.dict(sys.modules, {"torch": None}):
            self.assertEqual(model.free_vram_mb(), 3333)

    def test_a_picture_is_refused_cleanly_before_any_load_when_the_room_is_too_small(self):
        events = []
        with tempfile.TemporaryDirectory() as folder:
            generator = Generator(GpuLock(Path(folder) / "gpu-lock"), FakeBackend(events, free_mb=1999), wall=wall_of(FakeChecker(events)))
            with self.assertRaises(GpuNotFree) as raised:
                generator.generate("a cat", 512, 512, 1)
        self.assertEqual((raised.exception.free_mb, raised.exception.needed_mb), (1999, 2000))
        self.assertIn("chat is not affected", str(raised.exception))
        self.assertEqual(events, ["free_vram_mb"])

    def test_an_unreadable_vram_reading_refuses_the_picture(self):
        events = []
        with tempfile.TemporaryDirectory() as folder:
            backend = FakeBackend(events, free_mb=vram.VramUnknown("nvidia-smi did not answer"))
            with self.assertRaises(GpuNotFree):
                Generator(GpuLock(Path(folder) / "gpu-lock"), backend, wall=wall_of(FakeChecker(events))).generate("a cat", 512, 512, 1)
        self.assertNotIn("load", events)

    def test_a_lock_that_cannot_be_read_counts_as_reserved(self):
        events = []
        with tempfile.TemporaryDirectory() as folder:
            lock = GpuLock(Path(folder) / "gpu-lock")
            with mock.patch.object(Path, "read_text", side_effect=PermissionError("denied")):
                with self.assertRaisesRegex(Busy, "could not be read"):
                    Generator(lock, FakeBackend(events), wall=wall_of(FakeChecker(events))).generate("a cat", 512, 512, 1)
        self.assertEqual(events, [])

    def test_an_empty_lock_file_still_counts_as_held(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "gpu-lock").write_text("")
            self.assertTrue(GpuLock(Path(folder) / "gpu-lock").holder_name())


class ServiceFailsClosedTests(unittest.TestCase):
    KEY = "k"

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.events = []

    def serve(self, screen, state=None, checker=None):
        wall = wall_of(checker or FakeChecker(self.events), first_no=screen)
        generator = Generator(GpuLock(Path(self.scratch.name) / "gpu-lock"), FakeBackend(self.events), wall=wall)
        if state is None:
            state = readiness.Readiness(generator, 512)
            state.state, state.reason = readiness.READY, ""
        handler = server.make_handler(generator, self.KEY, state, server.Backend(server.LOCAL, generator.backend, SETTINGS), wall)
        service = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=service.serve_forever, daemon=True).start()
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        return service.server_address[1]

    def post(self, port, prompt="a lighthouse"):
        request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/images/generations", data=json.dumps({"prompt": prompt}).encode(),
                                         headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.KEY}"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def health(self, port):
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=10) as response:
            return json.loads(response.read())

    def test_a_screen_that_crashes_gets_a_clean_refusal(self):
        def broken_screen(prompt):
            raise RuntimeError("screen broke")

        port = self.serve(broken_screen)
        with self.assertLogs("imagegen", level="ERROR"):
            status, body = self.post(port)
        self.assertEqual(status, 500)
        self.assertEqual(body["error"]["message"], server.CHECK_UNAVAILABLE)
        self.assertNotIn("load", self.events)

    def test_requests_are_refused_with_the_reason_until_the_model_is_ready(self):
        state = readiness.Readiness(problem="not diffusers format: /models/x has no readable model_index.json")
        port = self.serve(lambda prompt: None, state)
        status, body = self.post(port)
        self.assertEqual(status, 503)
        self.assertIn("not diffusers format", body["error"]["message"])
        health = self.health(port)
        self.assertFalse(health["model_ready"])
        self.assertIn("not diffusers format", health["reason"])
        self.assertEqual(self.events.count("load"), 0)

    def test_health_reports_ready_with_the_vram_needed_against_what_is_free(self):
        health = self.health(self.serve(lambda prompt: None))
        self.assertTrue(health["model_ready"])
        self.assertEqual(health["picture_check"], "ready")
        self.assertEqual((health["vram_needed_mb"], health["vram_free_mb"]), (2000, 4000))
        self.assertEqual(health["sizes"], {"smallest_side": 512, "largest_side": 768})

    def test_health_reads_the_free_vram_once_per_window_with_a_timeout_under_the_brains(self):
        port = self.serve(lambda prompt: None)
        for _ in range(3):
            self.assertEqual(self.health(port)["vram_free_mb"], 4000)
        self.assertEqual(self.events.count("free_vram_mb"), 1)
        self.assertEqual(server.HEALTH_VRAM_SECONDS, 30)
        self.assertLess(server.HEALTH_SMI_TIMEOUT_SECONDS, 3)

    def test_health_passes_its_short_timeout_to_the_vram_reading(self):
        backend = FakeBackend(self.events)
        server.free_vram_now(server.Backend(server.LOCAL, backend, SETTINGS), server.HEALTH_SMI_TIMEOUT_SECONDS)
        self.assertEqual(backend.read_timeout, server.HEALTH_SMI_TIMEOUT_SECONDS)

    def test_health_is_not_ready_without_a_picture_check(self):
        health = self.health(self.serve(lambda prompt: None, checker=FakeChecker(self.events, set_up=False)))
        self.assertFalse(health["model_ready"])
        self.assertEqual(health["picture_check"], "missing")


class PinnedPictureCheckTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.folder = Path(self.scratch.name) / "check"
        self.folder.mkdir()
        write_json(self.folder / "config.json", {"id2label": {"0": "normal", "1": "unsafe"}})
        write_json(self.folder / "preprocessor_config.json", {"size": 224})
        (self.folder / "model.safetensors").write_bytes(b"weights")
        self.pinned = folder_sha256(self.folder)

    def prepared(self):
        checker = PictureClassifier(self.folder, self.pinned)
        loaded = SimpleNamespace(AutoImageProcessor=SimpleNamespace(from_pretrained=lambda folder, **options: "processor"),
                                 AutoModelForImageClassification=SimpleNamespace(from_pretrained=self.fail_if_loaded))
        with mock.patch.dict(sys.modules, {"transformers": loaded}):
            checker.prepare()
        return checker

    def fail_if_loaded(self, folder, **options):
        raise AssertionError("files that are not pinned must never be loaded")

    def test_swapped_labels_are_refused_before_loading(self):
        write_json(self.folder / "config.json", {"id2label": {"0": "unsafe", "1": "normal"}})
        with self.assertLogs("imagegen", level="ERROR"), self.assertRaisesRegex(CheckUnavailable, "not the pinned files"):
            self.prepared()

    def test_a_changed_preprocessor_is_refused(self):
        write_json(self.folder / "preprocessor_config.json", {"size": 8})
        with self.assertLogs("imagegen", level="ERROR"), self.assertRaises(CheckUnavailable):
            self.prepared()

    def test_an_extra_file_in_the_folder_is_refused(self):
        (self.folder / "model.safetensors.index.json").write_text("{}")
        with self.assertLogs("imagegen", level="ERROR"), self.assertRaisesRegex(CheckUnavailable, "not pinned"):
            self.prepared()

    def test_a_refused_check_stays_refused_and_refuses_pictures(self):
        write_json(self.folder / "config.json", {"id2label": {"0": "unsafe", "1": "normal"}})
        checker = PictureClassifier(self.folder, self.pinned)
        with self.assertLogs("imagegen", level="ERROR"), self.assertRaises(CheckUnavailable):
            checker.prepare()
        self.assertFalse(checker.is_set_up())
        with self.assertRaises(CheckUnavailable):
            checker.look(PNG)


class FakeDownload(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class PictureCheckSetupTests(unittest.TestCase):
    CONTENT = {"config.json": b'{"id2label": {"0": "normal", "1": "unsafe"}}', "preprocessor_config.json": b"{}",
               "model.safetensors": b"weights"}

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.folder = Path(self.scratch.name) / "picture-check"
        pins = {name: hashlib.sha256(data).hexdigest() for name, data in self.CONTENT.items()}
        patch = mock.patch.dict(setup_picture_check.FILE_SHA256, pins)
        patch.start()
        self.addCleanup(patch.stop)
        self.fetched = []

    def opener(self, url, timeout):
        self.fetched.append(url)
        name = url.rsplit("/", 1)[-1]
        return FakeDownload(b"tampered" if name == getattr(self, "tampered", "") else self.CONTENT[name])

    def test_the_pinned_files_are_fetched_from_the_pinned_revision_and_match_the_service_digest(self):
        digest = setup_picture_check.set_up(self.folder, opener=self.opener)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), sorted(self.CONTENT))
        self.assertEqual(digest, folder_sha256(self.folder))
        self.assertEqual(digest, setup_picture_check.pinned_folder_sha256())
        self.assertTrue(all(f"/resolve/{setup_picture_check.REVISION}/" in url for url in self.fetched))

    def test_a_file_with_the_wrong_hash_leaves_nothing_behind(self):
        self.tampered = "preprocessor_config.json"
        with self.assertRaises(setup_picture_check.SetupFailed):
            setup_picture_check.set_up(self.folder, opener=self.opener)
        self.assertFalse(self.folder.exists())
        self.assertEqual([path.name for path in self.folder.parent.iterdir()], [])

    def test_a_folder_holding_other_files_is_left_alone(self):
        self.folder.mkdir()
        (self.folder / "notes.txt").write_text("mine")
        with self.assertRaises((setup_picture_check.SetupFailed, OSError)):
            setup_picture_check.set_up(self.folder, opener=self.opener)
        self.assertEqual((self.folder / "notes.txt").read_text(), "mine")

    def test_the_service_defaults_to_the_pinned_digest(self):
        self.assertEqual(len(setup_picture_check.pinned_folder_sha256()), 64)


class KeyFileTests(unittest.TestCase):
    def test_the_key_file_must_be_mode_600(self):
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder) / "key"
            key.write_text("secret\n")
            key.chmod(0o644)
            with self.assertRaisesRegex(SystemExit, "chmod 600"):
                server.read_key(key)
            key.chmod(0o600)
            self.assertEqual(server.read_key(key), "secret")


def unit_settings() -> list[tuple[str, str]]:
    lines = [line.strip() for line in UNIT_FILE.read_text().splitlines()]
    return [tuple(line.split("=", 1)) for line in lines if "=" in line]


class UnitHardeningTests(unittest.TestCase):
    def test_the_service_runs_as_its_own_user_with_no_capabilities(self):
        settings = unit_settings()
        for setting in (("User", "arty-image"), ("Group", "arty-image"), ("CapabilityBoundingSet", ""),
                        ("AmbientCapabilities", ""), ("NoNewPrivileges", "yes")):
            with self.subTest(setting=setting):
                self.assertIn(setting, settings)

    def test_it_starts_after_the_engine_but_never_pulls_it_in(self):
        settings = dict(unit_settings())
        self.assertIn("arty-engine.service", settings["After"])
        self.assertNotIn("Wants", settings)
        self.assertNotIn("Requires", settings)


CHAT_MODEL_WORDS = ("num_ctx", "keep_alive", "/api/generate", "/api/chat", "/api/ps", "11438", "unload", "/api/pull")


class ChatModelUntouchedTests(unittest.TestCase):
    def test_no_image_service_code_talks_to_the_chat_engine(self):
        for path in sorted((ROOT / "imagegen").glob("*.py")):
            text = path.read_text()
            for word in CHAT_MODEL_WORDS:
                with self.subTest(path=path.name, word=word):
                    self.assertNotIn(word, text)

    def test_the_gpu_lock_is_never_written_by_the_service(self):
        for path in sorted((ROOT / "imagegen").glob("*.py")):
            with self.subTest(path=path.name):
                self.assertNotRegex(path.read_text(), r"(?:lock|LOCK)\w*\.(?:write|touch|unlink|open)\b")

    def test_a_full_picture_and_a_readiness_check_leave_no_lock_behind(self):
        events = []
        with tempfile.TemporaryDirectory() as folder:
            lock = Path(folder) / "gpu-lock"
            generator = Generator(GpuLock(lock), FakeBackend(events), wall=wall_of(FakeChecker(events)))
            state = readiness.Readiness(generator, 512)
            state.check_once()
            generator.generate("a cat", 512, 512, 1)
            self.assertFalse(lock.exists())
        self.assertTrue(state.is_ready())


class StartsWithoutAModelTests(unittest.TestCase):
    def started(self, **settings) -> tuple[str, int | None]:
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder) / "key"
            key.write_text("k")
            key.chmod(0o600)
            environment = {**os.environ, "IMAGE_GEN_KEY_FILE": str(key), "IMAGE_GEN_SCREEN_DIR": str(BRAIN_DIR),
                           "IMAGE_GEN_PORT": "0", "PYTHONPATH": str(ROOT), "IMAGE_GEN_GPU_LOCK": str(Path(folder) / "gpu-lock")}
            for name in ("IMAGE_GEN_MODEL", "IMAGE_CLASSIFIER", server.ALLOW_ADULT_SETTING):
                environment.pop(name, None)
            environment.update(settings)
            started = subprocess.Popen([sys.executable, "-m", "imagegen.server"], cwd=ROOT, env=environment,
                                       stderr=subprocess.PIPE, text=True)
            self.addCleanup(started.kill)
            seen, listening = [], False
            for line in started.stderr:
                seen.append(line)
                if "listening on" in line:
                    listening = True
                    break
            exit_code = None if listening else started.wait(10)
            started.kill()
            started.wait(10)
        return "".join(seen), exit_code

    def test_the_service_starts_strict_and_says_what_is_missing(self):
        log, exit_code = self.started()
        self.assertIsNone(exit_code)
        self.assertIn(server.NO_MODEL_SET, log)
        self.assertIn("every picture request is refused", log)
        self.assertIn(server.ADULT_PICTURES_NOT_IN_THIS_VERSION, log)
        self.assertIn("GPU lock file:", log)
        self.assertIn("listening on", log)

    def test_the_service_starts_with_adult_pictures_set_to_off(self):
        for value in ("0", "false", "no", "off", ""):
            with self.subTest(value=value):
                log, exit_code = self.started(**{server.ALLOW_ADULT_SETTING: value})
                self.assertIsNone(exit_code)
                self.assertIn("listening on", log)

    def test_the_service_refuses_to_start_when_adult_pictures_are_turned_on(self):
        log, exit_code = self.started(**{server.ALLOW_ADULT_SETTING: "1"})
        self.assertNotEqual(exit_code, 0)
        self.assertNotIn("listening on", log)
        self.assertIn(f"{server.ALLOW_ADULT_SETTING} is '1', but adult pictures are not in this version", log)


class AdultPicturesNotInThisVersionTests(unittest.TestCase):
    def test_every_value_that_turns_adult_pictures_on_stops_the_start(self):
        for value in ("1", "true", "TRUE", "yes", " on ", "On"):
            with self.subTest(value=value), self.assertRaises(SystemExit) as stopped:
                server.refuse_to_start_with_adult_pictures({server.ALLOW_ADULT_SETTING: value})
            self.assertIn("adult pictures are not in this version", str(stopped.exception))
            self.assertIn("not starting", str(stopped.exception))

    def test_an_unknown_value_stops_the_start_too(self):
        for value in ("maybe", "2", "adult"):
            with self.subTest(value=value), self.assertRaises(SystemExit) as stopped:
                server.refuse_to_start_with_adult_pictures({server.ALLOW_ADULT_SETTING: value})
            self.assertIn("adult pictures are not in this version", str(stopped.exception))

    def test_off_or_missing_lets_the_service_start(self):
        for environ in ({}, {server.ALLOW_ADULT_SETTING: ""}, {server.ALLOW_ADULT_SETTING: "0"},
                        {server.ALLOW_ADULT_SETTING: "false"}, {server.ALLOW_ADULT_SETTING: " Off "}):
            with self.subTest(environ=environ):
                self.assertIsNone(server.refuse_to_start_with_adult_pictures(environ))

    def test_health_always_says_adult_pictures_are_off_and_why(self):
        state = readiness.Readiness(problem="")
        state.state, state.reason = readiness.READY, ""
        backend = server.Backend(server.LOCAL, FakeBackend([]), SETTINGS)
        for checker in (PictureClassifier(None), FakeChecker([])):
            with self.subTest(checker=checker):
                body = server.health_body(backend, None, state, wall_of(checker))
                self.assertIs(body["adult_pictures"], False)
                self.assertEqual(body["adult_pictures_reason"], server.ADULT_PICTURES_NOT_IN_THIS_VERSION)

    def test_the_service_has_no_age_check_or_adult_screen(self):
        for name in ("AgeCheck", "AdultPictureCheck", "age_label_ids"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(classifier, name))
        for name in ("AGE_CHECK", "AGE_REPO_ID", "AGE_FILE_SHA256"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(setup_picture_check, name))
        self.assertFalse(hasattr(prompt_screen, "ADULT_SCREEN"))

    def test_the_setup_script_has_no_age_option(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("sys.stderr", new_callable=io.StringIO), \
                self.assertRaises(SystemExit) as stopped:
            setup_picture_check.main(["--age", str(Path(folder) / "age-check")])
        self.assertNotEqual(stopped.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
