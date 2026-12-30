import contextlib
import io
import json
import os
import re
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import add_on_trainer  # noqa: E402
import job_gate  # noqa: E402
import lesson_files  # noqa: E402
import settings  # noqa: E402
import train_add_on  # noqa: E402
import trainable_model  # noqa: E402
from trainable_model import GIB  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "docs" / "learning-from-failures.md"
SMALL = 1_500_000_000
PROMPTS = ("apples", "tyres", "violin", "passport", "garden", "library", "dentist", "oven", "parcel", "bike", "candles", "printer")
HELD_BACK_PROMPTS = ("piano", "kettle", "train", "wallpaper", "compost", "yoga")
STEPS = train_add_on.ROUNDS * 3
A_CARD = train_add_on.Card("1", "a 12 GB card", 12 * GIB, 11 * GIB)


def lesson(prompt):
    return {"id": f"case-{prompt}", "prompt": prompt, "tools": [], "messages": [
        {"role": "user", "content": prompt}, {"role": "assistant", "content": "", "tool_calls": []}]}


class StandInTrainer:
    def __init__(self, losses=(), at_step=lambda step: None, unfit=()):
        self.seen, self.restored, self.losses, self.at_step, self.left_out = [], None, list(losses), at_step, dict(unfit)
        self.environment = dict(os.environ)

    def unfit(self, lessons):
        return self.left_out

    def learn(self, batch):
        self.seen.append([item["id"] for item in batch])
        self.at_step(len(self.seen))
        return self.losses.pop(0) if self.losses else 0.5

    def save(self, folder):
        (folder / "weights").write_text(json.dumps(self.seen), encoding="utf-8")

    def restore(self, folder):
        self.restored = folder.name
        self.seen = json.loads((folder / "weights").read_text(encoding="utf-8"))

    def save_add_on(self, folder):
        (folder / "weights").write_text(json.dumps(self.seen), encoding="utf-8")


class WithAModel(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.model = self.folder / "small-model"
        self.write_model()

    def write_model(self, kind="BF16", weights=SMALL, template="{% if tools %}", **config):
        self.model.mkdir(exist_ok=True)
        settings = {"architectures": ["SmallForCausalLM"], **config}
        (self.model / "config.json").write_text(json.dumps(settings), encoding="utf-8")
        (self.model / "tokenizer_config.json").write_text(json.dumps({"chat_template": template}), encoding="utf-8")
        header = json.dumps({"__metadata__": {"format": "pt"}, "layer": {"dtype": kind, "shape": [weights // 1000, 1000], "data_offsets": [0, 0]}})
        (self.model / "model.safetensors").write_bytes(struct.pack("<Q", len(header)) + header.encode())

    def refusal(self, given=None):
        with self.assertRaises(trainable_model.CannotBeTrained) as refused:
            trainable_model.described(str(given or self.model))
        return str(refused.exception)


class WhichModels(WithAModel):
    def test_a_small_model_with_whole_weights_can_be_trained(self):
        self.assertEqual(trainable_model.described(str(self.model)).weights, SMALL)

    def test_the_main_model_of_the_engine_can_not_be_trained(self):
        main = json.loads((ROOT / "brain" / "brain.json").read_text(encoding="utf-8"))["model"]
        self.assertIn("packed for running and can't be trained", self.refusal(main))

    def test_packed_weights_can_not_be_trained(self):
        self.write_model(quantization_config={"quant_method": "ptq1"})
        self.assertIn("packed for running (method: ptq1)", self.refusal())
        self.write_model(kind="U8")
        self.assertIn("weights are packed (U8) and can't be trained", self.refusal())
        (self.model / "model.safetensors").rename(self.model / "model.gguf")
        self.assertIn("GGUF files, which are packed", self.refusal())

    def test_a_large_model_can_not_be_trained(self):
        self.write_model(weights=27_000_000_000)
        self.assertIn("27.0 billion weights. Only small ones, up to 4 billion", self.refusal())

    def test_a_model_of_another_kind_says_why(self):
        for settings, words in (({"architectures": ["SmallForImageClassification"]}, "not a plain chat model"),
                                ({"auto_map": {"AutoModel": "code.py"}}, "program code from its own folder"),
                                ({"template": "plain"}, "no place for tools")):
            with self.subTest(words=words):
                self.write_model(**settings)
                self.assertIn(words, self.refusal())

    def test_damaged_files_are_told_and_not_a_crash(self):
        for name, content in (("model.safetensors", b"\xff" * 20), ("model.safetensors", b""), ("config.json", b"{"), ("config.json", b"[]")):
            with self.subTest(name=name, content=content):
                self.write_model()
                (self.model / name).write_bytes(content)
                self.assertRegex(self.refusal(), "can't be read|no readable|does not describe")


class Training(WithAModel):
    def setUp(self):
        super().setUp()
        self.export, self.out, self.lock = self.folder / "export", self.folder / "out", self.folder / "gpu-lock"
        lesson_files.write_export(self.export, [lesson(prompt) for prompt in PROMPTS], [lesson(prompt) for prompt in HELD_BACK_PROMPTS])
        self.enterContext(unittest.mock.patch.dict(os.environ))
        self.machine = {"cards": [A_CARD], "free_memory": 16 * GIB, "free_disk": 100 * GIB, "missing_library": []}
        for name in self.machine:
            self.enterContext(unittest.mock.patch.object(train_add_on, name, lambda *given, name=name: self.machine[name]))
        self.printed = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def run_it(self, trainer=None, command="train", out=None, lock_named=True):
        def make(model):
            if trainer is None:
                raise AssertionError("the model was loaded")
            trainer.environment = dict(os.environ)
            self.assertTrue(self.lock.exists())
            return trainer
        return train_add_on.main([command, "--model", str(self.model), "--export", str(self.export), "--out", str(out or self.out),
                                  *(("--gpu-lock", str(self.lock)) if lock_named else ())], make)

    def add_on(self):
        return json.loads((self.out / "add-on" / "weights").read_text(encoding="utf-8"))


class BeforeItStarts(Training):
    def assert_refused(self, *words):
        for command in ("check", "train"):
            self.assertEqual(self.run_it(command=command), train_add_on.REFUSED)
        for said in words:
            self.assertIn(said, self.errors.getvalue())
        self.assertFalse(self.out.exists())

    def test_every_problem_of_the_machine_is_told_at_once(self):
        self.machine.update(cards=[], free_memory=GIB, free_disk=GIB, missing_library=["torch", "peft"])
        self.lock.write_text("someone", encoding="utf-8")
        self.assert_refused("no NVIDIA card answers", "only 1.0 GB of memory is free", "only 1.0 GB of disk is free",
                            "not installed (torch, peft)", "the GPU is reserved")
        self.assertEqual(self.lock.read_text(encoding="utf-8"), "someone")

    def test_a_card_that_is_too_small_and_one_that_is_in_use_are_told_apart(self):
        self.machine["cards"] = [A_CARD._replace(total=4 * GIB, free=4 * GIB)]
        self.assert_refused("has 4.0 GB, and this model needs about 5.8 GB")
        self.machine["cards"] = [A_CARD._replace(free=GIB)]
        self.assert_refused("only 1.0 GB of the card", "Unload the engine's models first")

    def test_a_model_that_can_not_be_trained_is_told_before_anything_else(self):
        self.machine["cards"] = []
        self.write_model(quantization_config={"quant_method": "ptq1"})
        self.assert_refused("packed for running")
        self.assertNotIn("NVIDIA", self.errors.getvalue())

    def test_a_changed_or_missing_export_is_refused(self):
        (self.export / lesson_files.TRAINING_FILE).write_text("{}\n", encoding="utf-8")
        self.assert_refused("changed after the export")

    def test_check_says_it_is_ready_and_starts_nothing(self):
        self.assertEqual(self.run_it(command="check"), 0)
        self.assertIn("ready: 1.5 billion weights, 12 tasks", self.printed.getvalue())
        self.assertFalse(self.out.exists() or self.lock.exists())

    def configured(self, text):
        path = self.folder / "brain.json"
        path.write_text(text, encoding="utf-8")
        self.enterContext(unittest.mock.patch.object(settings, "CONFIG_FILE", str(path)))

    def test_the_lock_is_the_one_the_other_jobs_use(self):
        self.enterContext(unittest.mock.patch.object(job_gate, "DEFAULT_LOCK_FILE", "/proc/1/root/gpu-lock"))
        self.configured(json.dumps({"jobs": {"gpu_lock": str(self.lock)}}))
        self.assertEqual(self.run_it(command="check", lock_named=False), 0, self.errors.getvalue())
        self.assertEqual(self.run_it(StandInTrainer(), lock_named=False), 0, self.errors.getvalue())
        self.lock.write_text("someone", encoding="utf-8")
        self.assertEqual(self.run_it(command="check", lock_named=False), train_add_on.REFUSED)
        self.assertIn(f"the GPU is reserved for other work ({self.lock})", self.errors.getvalue())

    def test_without_a_setting_the_lock_is_the_usual_one(self):
        self.enterContext(unittest.mock.patch.object(job_gate, "DEFAULT_LOCK_FILE", str(self.lock)))
        self.enterContext(unittest.mock.patch.object(settings, "CONFIG_FILE", str(self.folder / "none.json")))
        self.assertEqual(train_add_on.usual_lock(), self.lock)
        for text in ("{}", '{"jobs": {}}', '{"jobs": null}'):
            with self.subTest(text=text):
                self.configured(text)
                self.assertEqual(train_add_on.usual_lock(), self.lock)

    def test_settings_that_can_not_be_read_do_not_pass_for_a_free_card(self):
        for text in ("{", "[]", '{"jobs": 5}'):
            with self.subTest(text=text):
                self.configured(text)
                self.assertEqual(self.run_it(command="check", lock_named=False), train_add_on.REFUSED)
        self.assertEqual(self.errors.getvalue().count("Name it with --gpu-lock"), 3)

    def test_a_folder_that_others_can_read_is_refused_and_left_as_it_is(self):
        self.out = self.folder / "shared"
        self.out.mkdir()
        for mode in (0o755, 0o750, 0o701, 0o1777):
            os.chmod(self.out, mode)
            for command in ("check", "train"):
                with self.subTest(mode=oct(mode), command=command):
                    self.assertEqual(self.run_it(command=command), train_add_on.REFUSED)
                    self.assertEqual((stat.S_IMODE(self.out.stat().st_mode), list(self.out.iterdir())), (mode, []))
        self.assertIn(f"other accounts can get into {self.out}", self.errors.getvalue())

    def test_a_folder_of_another_account_or_a_file_is_refused(self):
        self.out.mkdir(mode=0o700)
        with unittest.mock.patch.object(lesson_files.os, "geteuid", return_value=os.geteuid() + 1):
            self.assertEqual(self.run_it(command="check"), train_add_on.REFUSED)
        self.out.rmdir()
        self.out.write_text("mine", encoding="utf-8")
        self.assertEqual(self.run_it(), train_add_on.REFUSED)
        for words in (f"{self.out} belongs to another account", f"{self.out} is not a folder"):
            self.assertIn(words, self.errors.getvalue())

    def test_a_private_folder_that_is_there_already_keeps_its_rights(self):
        self.out.mkdir()
        os.chmod(self.out, 0o1700)
        self.assertEqual(self.run_it(StandInTrainer()), 0, self.errors.getvalue())
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode), 0o1700)

    def test_the_card_is_read_from_what_the_driver_prints(self):
        printed = subprocess.CompletedProcess((), 0, "0, Big Card, 12288, 11000\n1, Other, 8192, 100\n")
        with unittest.mock.patch.object(train_add_on.subprocess, "run", return_value=printed):
            found = CARDS()
        self.assertEqual(found, [train_add_on.Card("0", "Big Card", 12 * GIB, 11000 * train_add_on.MIB),
                                 train_add_on.Card("1", "Other", 8 * GIB, 100 * train_add_on.MIB)])
        for failure in (FileNotFoundError(), subprocess.TimeoutExpired("nvidia-smi", 1)):
            with unittest.mock.patch.object(train_add_on.subprocess, "run", side_effect=failure):
                self.assertEqual(CARDS(), [])

    def test_free_memory_and_disk_are_read_from_the_system(self):
        listed = self.folder / "meminfo"
        listed.write_text("MemTotal: 9 kB\nMemAvailable:   2048 kB\n", encoding="ascii")
        self.assertEqual(FREE_MEMORY(listed), 2 * train_add_on.MIB)
        self.assertGreater(FREE_DISK(self.folder / "not" / "there" / "yet"), 0)


CARDS, FREE_MEMORY, FREE_DISK = train_add_on.cards, train_add_on.free_memory, train_add_on.free_disk


class WhileItRuns(Training):
    def test_a_whole_run_learns_every_task_each_round_and_writes_the_add_on(self):
        trainer = StandInTrainer()
        self.assertEqual(self.run_it(trainer), 0, self.errors.getvalue())
        learned = [name for batch in trainer.seen for name in batch]
        self.assertEqual({learned.count(f"case-{prompt}") for prompt in PROMPTS}, {train_add_on.ROUNDS})
        self.assertEqual(self.add_on(), trainer.seen)
        self.assertFalse({f"case-{prompt}" for prompt in HELD_BACK_PROMPTS} & set(learned))
        self.assertIn("It is not in use", self.printed.getvalue())
        self.assertFalse(self.lock.exists())

    def test_the_library_is_kept_offline_and_on_the_chosen_card(self):
        trainer = StandInTrainer()
        self.run_it(trainer)
        self.assertLessEqual(train_add_on.STAYS_OFFLINE.items(), trainer.environment.items())
        self.assertEqual(trainer.environment["CUDA_VISIBLE_DEVICES"], "1")

    def test_a_stop_saves_the_step_and_the_next_run_ends_with_the_same_add_on(self):
        self.run_it(StandInTrainer(), out=self.folder / "in-one-go")
        whole = json.loads((self.folder / "in-one-go" / "add-on" / "weights").read_text(encoding="utf-8"))
        for number in train_add_on.STOP_SIGNALS:
            with self.subTest(signal=number):
                self.out = self.folder / f"out-{number}"
                before = signal.getsignal(number)
                stopped = StandInTrainer(at_step=lambda step, number=number: step == 2 and os.kill(os.getpid(), number))
                self.assertEqual(self.run_it(stopped), train_add_on.STOPPED)
                self.assertEqual((len(stopped.seen), signal.getsignal(number)), (2, before))
                self.assertFalse(self.lock.exists() or (self.out / lesson_files.ADD_ON_FILE).exists())
                rest = StandInTrainer()
                self.assertEqual(self.run_it(rest), 0)
                self.assertEqual((rest.restored, self.add_on()), ("save-000002", whole))

    def test_a_crash_goes_on_from_the_last_save_and_frees_the_card(self):
        def crash(step):
            if step == train_add_on.STEPS_PER_SAVE + 2:
                raise RuntimeError("out of memory")
        self.assertEqual(self.run_it(StandInTrainer(at_step=crash)), train_add_on.FAILED)
        self.assertIn("RuntimeError: out of memory", self.errors.getvalue())
        self.assertFalse(self.lock.exists())
        rest = StandInTrainer()
        self.assertEqual(self.run_it(rest), 0)
        self.assertEqual((rest.restored, len(rest.seen)), ("save-000005", STEPS))

    def test_a_save_that_breaks_off_leaves_the_one_before_it(self):
        trainer = StandInTrainer()
        with unittest.mock.patch.object(train_add_on, "STEPS_PER_SAVE", 2), \
                unittest.mock.patch.object(trainer, "save", side_effect=[None, OSError("disk full")]):
            self.assertEqual(self.run_it(trainer), train_add_on.FAILED)
        self.assertEqual([path.name for path in train_add_on.saves(self.out)], ["save-000002"])

    def test_a_closed_terminal_stops_it_like_the_other_signals(self):
        self.assertEqual(set(train_add_on.STOP_SIGNALS), {signal.SIGHUP, signal.SIGINT, signal.SIGTERM})

    def test_a_save_gets_its_name_only_when_it_is_whole(self):
        trainer, seen = StandInTrainer(), []
        write = trainer.save

        def watched(folder):
            write(folder)
            seen.append((folder.name.endswith(train_add_on.UNFINISHED_SUFFIX), len(train_add_on.saves(self.out))))
        trainer.save = watched
        with unittest.mock.patch.object(train_add_on, "STEPS_PER_SAVE", 2), \
                unittest.mock.patch.object(lesson_files, "write_json", side_effect=[None, OSError("disk full")]):
            self.assertEqual(self.run_it(trainer), train_add_on.FAILED)
        self.assertEqual(seen, [(True, 0), (True, 1)])
        self.assertEqual([path.name for path in train_add_on.saves(self.out)], ["save-000002"])

    def test_a_lock_taken_after_the_checks_is_left_to_its_holder(self):
        def someone_else_was_faster():
            self.lock.write_text("someone", encoding="utf-8")
        with unittest.mock.patch.object(train_add_on, "use_the_freest_card", someone_else_was_faster):
            self.assertEqual(self.run_it(), train_add_on.REFUSED)
        self.assertIn("was just reserved for other work", self.errors.getvalue())
        self.assertEqual(self.lock.read_text(encoding="utf-8"), "someone")

    def test_only_the_last_saves_are_kept_and_they_are_private(self):
        with unittest.mock.patch.object(train_add_on, "STEPS_PER_SAVE", 1):
            self.run_it(StandInTrainer())
        found = train_add_on.saves(self.out)
        self.assertEqual([path.name for path in found], ["save-000008", "save-000009"])
        self.assertEqual({stat.S_IMODE(path.stat().st_mode) for path in (self.out, *found)}, {0o700})

    def test_progress_of_another_model_or_export_is_never_gone_on_with(self):
        self.run_it(StandInTrainer(at_step=lambda step: os.kill(os.getpid(), signal.SIGTERM)))
        self.write_model(weights=SMALL + 1000)
        self.assertEqual(self.run_it(), train_add_on.REFUSED)
        self.assertIn("progress of another model or export", self.errors.getvalue())

    def test_numbers_that_run_away_end_the_run(self):
        self.assertEqual(self.run_it(StandInTrainer(losses=[0.5, float("nan")])), train_add_on.FAILED)
        self.assertIn("ran away at step 2", self.errors.getvalue())
        self.assertFalse((self.out / lesson_files.ADD_ON_FILE).exists())

    def test_a_task_that_does_not_fit_is_named_and_left_out(self):
        trainer = StandInTrainer(unfit={"case-apples": "it is too long"})
        self.assertEqual(self.run_it(trainer), 0)
        self.assertIn("left out case-apples: it is too long", self.printed.getvalue())
        self.assertNotIn("case-apples", {name for batch in trainer.seen for name in batch})
        every = {f"case-{prompt}": "too long" for prompt in PROMPTS}
        self.assertEqual(self.run_it(StandInTrainer(unfit=every), out=self.folder / "none"), train_add_on.REFUSED)

    def test_a_finished_run_is_not_done_again(self):
        self.run_it(StandInTrainer())
        self.assertEqual(self.run_it(), 0)
        self.assertIn("already done", self.printed.getvalue())

    def test_the_lock_is_one_the_brain_clears_when_its_holder_is_gone(self):
        with train_add_on.reserved_card(self.lock):
            self.assertTrue(job_gate.lock_is_held(self.lock))
            self.assertFalse(job_gate.lock_is_held(self.lock, pid_alive=lambda pid: False))
        with self.assertRaises(train_add_on.NotStarted), train_add_on.reserved_card(self.folder / "missing" / "lock"):
            pass


class WhatTheModelSees(unittest.TestCase):
    messages = [{"role": "user", "content": "u"}, {"role": "assistant", "content": "abc"}, {"role": "tool", "content": "t"},
                {"role": "assistant", "content": "de"}]

    @staticmethod
    def tokens(messages, tools, asks):
        written = "".join(f"<{'A' if message['role'] == 'assistant' else 'x'}>{message['content']}" for message in messages)
        return list(map(ord, written + ("<A>" if asks else "")))

    def test_only_the_models_own_words_are_learned(self):
        pieces = add_on_trainer.pieces_of({"messages": self.messages, "tools": []}, self.tokens)
        learned = ["".join(chr(token) for token in wanted if token != add_on_trainer.NOT_LEARNED) for _, wanted in pieces]
        self.assertEqual(learned, ["abc", "de"])
        self.assertTrue(all(len(tokens) == len(wanted) for tokens, wanted in pieces))

    def test_a_task_the_template_or_the_window_can_not_hold_is_unfit(self):
        with self.assertRaisesRegex(add_on_trainer.Unfit, "chat template"):
            add_on_trainer.pieces_of({"messages": self.messages, "tools": []}, lambda messages, tools, asks: [len(messages), asks])
        with unittest.mock.patch.object(add_on_trainer, "MOST_TOKENS", 5), self.assertRaisesRegex(add_on_trainer.Unfit, "longer than 5"):
            add_on_trainer.pieces_of({"messages": self.messages, "tools": []}, self.tokens)


class WhatTheLibraryIsAsked(unittest.TestCase):
    def setUp(self):
        self.torch, self.transformers, self.peft = (unittest.mock.MagicMock() for _ in range(3))
        self.enterContext(unittest.mock.patch.dict(sys.modules, torch=self.torch, transformers=self.transformers, peft=self.peft))
        self.trainer = add_on_trainer.LoraTrainer(Path("small-model"))

    def test_no_code_of_the_model_is_run_and_nothing_is_fetched(self):
        loads = [getattr(self.transformers, name).from_pretrained for name in ("AutoTokenizer", "AutoModelForCausalLM")]
        for load in loads:
            load.assert_called_once()
            self.assertEqual((load.call_args.kwargs["trust_remote_code"], load.call_args.kwargs["local_files_only"]), (False, True))
        self.assertIs(loads[1].call_args.kwargs["use_safetensors"], True)

    def test_saved_progress_is_read_as_weights_only(self):
        self.trainer.restore(Path("save-000005"))
        self.torch.load.assert_called_once()
        self.assertIs(self.torch.load.call_args.kwargs["weights_only"], True)


class TheLibraryIsOptional(unittest.TestCase):
    def test_the_brain_and_these_scripts_load_without_it(self):
        blocked = "import sys; sys.modules.update(torch=None, transformers=None, peft=None); import add_on_trainer, train_add_on"
        done = subprocess.run([sys.executable, "-c", blocked], cwd=ROOT / "brain", capture_output=True, text=True, timeout=60,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_page_names_it_and_the_set_up_scripts_do_not(self):
        page = PAGE.read_text(encoding="utf-8")
        for words in (*train_add_on.LIBRARY, "train_add_on.py check", "train_add_on.py train", "up to 4 billion"):
            with self.subTest(words=words):
                self.assertIn(words, page)
        for script in ("provision.sh", "deploy.sh"):
            self.assertNotRegex((ROOT / script).read_text(encoding="utf-8"), re.compile(r"\bpeft\b"))


if __name__ == "__main__":
    unittest.main()
