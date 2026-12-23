import json
from dataclasses import dataclass
from pathlib import Path

MODEL_INDEX = "model_index.json"
CLASS_FIELD = "_class_name"
SCHEDULER_CONFIG = Path("scheduler") / "scheduler_config.json"
DENOISER_FOLDERS = ("unet", "transformer")
CONFIG_FILE = "config.json"
VAE_CONFIG = Path("vae") / CONFIG_FILE
FEW_STEP_SPACING = "trailing"
DISTILLED_FIELD = "time_cond_proj_dim"
FP16_MARK = ".fp16."
WEIGHTS_SUFFIX = ".safetensors"
FALLBACK_NATIVE_SIDE = 512
SMALLEST_NATIVE_SIDE = 256
LARGEST_NATIVE_SIDE = 2048
SIDE_STEP = 8
NO_FOLDER = "no model folder at {folder}"
NOT_DIFFUSERS = "not diffusers format: {folder} has no readable model_index.json naming its pipeline"
NOT_TEXT_TO_IMAGE = "not a text-to-image model: its pipeline {name} is not one this diffusers version can make pictures from text with"
NO_SAFETENSORS = "not diffusers format: {folder} has no .safetensors weights"


class ModelNotUsable(Exception):
    pass


@dataclass(frozen=True)
class ModelFolder:
    path: Path
    pipeline_class: str
    native_side: int
    few_step: bool
    fp16_variant: bool


def read_json(path: Path) -> dict:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def denoiser_config(folder: Path) -> dict:
    for name in DENOISER_FOLDERS:
        if found := read_json(folder / name / CONFIG_FILE):
            return found
    return {}


def vae_scale(folder: Path) -> int | None:
    channels = read_json(folder / VAE_CONFIG).get("block_out_channels")
    if not isinstance(channels, list) or not channels:
        return None
    return 2 ** (len(channels) - 1)


def native_side(folder: Path) -> int:
    sample_size = denoiser_config(folder).get("sample_size")
    scale = vae_scale(folder)
    if isinstance(sample_size, bool) or not isinstance(sample_size, int) or scale is None:
        return FALLBACK_NATIVE_SIDE
    side = sample_size * scale
    if not SMALLEST_NATIVE_SIDE <= side <= LARGEST_NATIVE_SIDE:
        return FALLBACK_NATIVE_SIDE
    return side - side % SIDE_STEP


def is_few_step(folder: Path) -> bool:
    spacing = read_json(folder / SCHEDULER_CONFIG).get("timestep_spacing")
    return spacing == FEW_STEP_SPACING or denoiser_config(folder).get(DISTILLED_FIELD) is not None


def weight_files(folder: Path) -> list[Path]:
    return [path for path in folder.rglob(f"*{WEIGHTS_SUFFIX}") if path.is_file()]


def has_fp16_variant(weights: list[Path]) -> bool:
    return any(FP16_MARK in path.name for path in weights)


def inspect_model_folder(folder: Path, text_to_image_pipelines) -> ModelFolder:
    folder = Path(folder)
    if not folder.is_dir():
        raise ModelNotUsable(NO_FOLDER.format(folder=folder))
    pipeline_class = read_json(folder / MODEL_INDEX).get(CLASS_FIELD)
    if not isinstance(pipeline_class, str) or not pipeline_class:
        raise ModelNotUsable(NOT_DIFFUSERS.format(folder=folder))
    if pipeline_class not in text_to_image_pipelines:
        raise ModelNotUsable(NOT_TEXT_TO_IMAGE.format(name=pipeline_class))
    weights = weight_files(folder)
    if not weights:
        raise ModelNotUsable(NO_SAFETENSORS.format(folder=folder))
    return ModelFolder(folder, pipeline_class, native_side(folder), is_few_step(folder), has_fp16_variant(weights))


def text_to_image_pipeline_names() -> frozenset[str]:
    from diffusers.pipelines.auto_pipeline import AUTO_TEXT2IMAGE_PIPELINES_MAPPING

    return frozenset(pipeline.__name__ for pipeline in AUTO_TEXT2IMAGE_PIPELINES_MAPPING.values())
