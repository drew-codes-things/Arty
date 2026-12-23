import gc
import inspect
import io
from collections.abc import Callable

from imagegen import vram
from imagegen.errors import GpuOutOfMemory
from imagegen.model_folder import ModelFolder
from imagegen.picture_settings import PictureSettings

FP16_VARIANT = "fp16"
DEFAULT_VRAM_CAP_MB = 1500
BYTES_PER_MB = 1024 * 1024
TOKENIZER_ATTRIBUTES = ("tokenizer", "tokenizer_2", "tokenizer_3")
GUIDANCE_ARGUMENT = "guidance_scale"
EVERY_STEP_ARGUMENT = "callback_on_step_end"
LOAD_OUT_OF_MEMORY = ("the graphics card had no room left for the image model within its {cap} MB cap, so this picture was "
                      "stopped; chat is not affected")
RENDER_OUT_OF_MEMORY = ("the image model needed more than its {cap} MB cap of the graphics card for this picture, so it was "
                        "stopped; chat is not affected")


class LocalModel:
    def __init__(self, folder: ModelFolder, settings: PictureSettings, vram_cap_mb: int = DEFAULT_VRAM_CAP_MB,
                 gpu_index: int = 0, read_free_vram=vram.free_vram_mb):
        self.folder, self.settings = folder, settings
        self.vram_cap_mb, self.gpu_index = vram_cap_mb, gpu_index
        self.read_free_vram = read_free_vram
        self.pipe = None

    def needed_vram_mb(self) -> int:
        return self.vram_cap_mb

    def load(self) -> None:
        import torch

        self.cap_this_process()
        ran_out = False
        try:
            self.pipe = self.build()
        except torch.OutOfMemoryError:
            ran_out = True
        if ran_out:
            self.free()
            raise GpuOutOfMemory(LOAD_OUT_OF_MEMORY.format(cap=self.vram_cap_mb))

    def cap_this_process(self) -> None:
        import torch

        _, total_bytes = torch.cuda.mem_get_info(self.gpu_index)
        torch.cuda.set_per_process_memory_fraction(min(1.0, self.vram_cap_mb * BYTES_PER_MB / total_bytes), self.gpu_index)

    def build(self):
        import torch
        from diffusers import AutoPipelineForText2Image

        quiet_library_messages()
        variant = FP16_VARIANT if self.folder.fp16_variant else None
        pipe = AutoPipelineForText2Image.from_pretrained(self.folder.path, torch_dtype=torch.float16, variant=variant,
                                                         use_safetensors=True)
        pipe.set_progress_bar_config(disable=True)
        pipe.enable_sequential_cpu_offload(gpu_id=self.gpu_index)
        return pipe

    def fitted(self, prompt: str) -> str:
        return clip_fitted(prompt, [tokenizer for name in TOKENIZER_ATTRIBUTES if (tokenizer := getattr(self.pipe, name, None))])

    def render(self, prompt: str, width: int, height: int, count: int, go_on: Callable[[], None]) -> list[bytes]:
        import torch

        torch.cuda.reset_peak_memory_stats(self.gpu_index)
        arguments = render_arguments(self.pipe, prompt, width, height, count, self.settings, go_on)
        ran_out = False
        try:
            images = self.pipe(**arguments).images
        except torch.OutOfMemoryError:
            ran_out = True
        if ran_out:
            raise GpuOutOfMemory(RENDER_OUT_OF_MEMORY.format(cap=self.vram_cap_mb))
        return [png_bytes(image) for image in images]

    def free(self) -> None:
        import torch

        self.pipe = None
        gc.collect()
        torch.cuda.empty_cache()

    def peak_vram_mb(self) -> int:
        import torch

        return torch.cuda.max_memory_allocated(self.gpu_index) // BYTES_PER_MB

    def free_vram_mb(self, timeout: float = vram.SMI_TIMEOUT_SECONDS) -> int:
        try:
            return self.read_free_vram(self.gpu_index, timeout=timeout)
        except vram.NoNvidiaSmi:
            return free_vram_mb_from_cuda(self.gpu_index)


def free_vram_mb_from_cuda(gpu_index: int) -> int:
    import torch

    free_bytes, _ = torch.cuda.mem_get_info(gpu_index)
    return free_bytes // BYTES_PER_MB


def render_arguments(pipe, prompt: str, width: int, height: int, count: int, settings: PictureSettings,
                     go_on: Callable[[], None]) -> dict:
    arguments = {"prompt": [prompt] * count, "width": width, "height": height, "num_inference_steps": settings.steps}
    taken = inspect.signature(pipe.__call__).parameters
    if GUIDANCE_ARGUMENT in taken:
        arguments[GUIDANCE_ARGUMENT] = settings.guidance
    if EVERY_STEP_ARGUMENT in taken:
        arguments[EVERY_STEP_ARGUMENT] = checked_every_step(go_on)
    return arguments


def checked_every_step(go_on: Callable[[], None]):
    def after_a_step(pipe, step, timestep, tensors):
        go_on()
        return tensors

    return after_a_step


def quiet_library_messages() -> None:
    from diffusers.utils import logging as diffusers_logging
    from transformers.utils import logging as transformers_logging

    for library in (diffusers_logging, transformers_logging):
        library.set_verbosity_error()
        library.disable_progress_bar()


def clip_fitted(prompt: str, tokenizers) -> str:
    for tokenizer in tokenizers:
        limit = tokenizer.model_max_length
        if len(tokenizer(prompt)["input_ids"]) > limit:
            prompt = tokenizer.decode(tokenizer(prompt, truncation=True, max_length=limit)["input_ids"], skip_special_tokens=True)
    return prompt


def png_bytes(image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
