import json
import math
import struct
from pathlib import Path
from typing import NamedTuple

GIB = 1024 ** 3
BYTES_PER_WEIGHT = 2
MOST_WEIGHTS = 4_000_000_000
MOST_HEADER_BYTES = 100_000_000
HEADER_LENGTH = struct.Struct("<Q")
WHOLE_WEIGHT_TYPES = frozenset({"F16", "BF16", "F32", "F64"})
CHAT_MODEL_ENDING = "ForCausalLM"
TEMPLATE_FILES = ("chat_template.jinja", "tokenizer_config.json")
ORIGINAL_NEEDED = "Give the folder with the original, unpacked weights (config.json and .safetensors files) of a small model."


class CannotBeTrained(ValueError):
    pass


class Model(NamedTuple):
    folder: Path
    weights: int
    fingerprint: tuple

    @property
    def bytes_loaded(self) -> int:
        return self.weights * BYTES_PER_WEIGHT


def read_config(folder: Path) -> dict:
    try:
        facts = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CannotBeTrained(f"{folder} has no readable config.json ({type(error).__name__}). {ORIGINAL_NEEDED}") from None
    if not isinstance(facts, dict):
        raise CannotBeTrained(f"{folder}/config.json does not describe a model. {ORIGINAL_NEEDED}")
    return facts


def tensors_in(path: Path) -> dict:
    try:
        with open(path, "rb") as handle:
            length = HEADER_LENGTH.unpack(handle.read(HEADER_LENGTH.size))[0]
            if length > MOST_HEADER_BYTES:
                raise ValueError("header too long")
            header = json.loads(handle.read(length))
        return {name: (tensor["dtype"], math.prod(tensor["shape"])) for name, tensor in header.items() if name != "__metadata__"}
    except (OSError, ValueError, struct.error, KeyError, TypeError, AttributeError) as error:
        raise CannotBeTrained(f"the weights in {path} can't be read ({type(error).__name__})") from None


def refuse_a_packed_folder(folder: Path, facts: dict) -> None:
    if packed := facts.get("quantization_config"):
        method = packed.get("quant_method", "unknown") if isinstance(packed, dict) else "unknown"
        raise CannotBeTrained(f"this model is packed for running (method: {method}), and packed weights can't be trained. {ORIGINAL_NEEDED}")
    if not any(folder.glob("*.safetensors")):
        kind = "GGUF files, which are packed for running and can't be trained" if any(folder.glob("*.gguf")) else "no .safetensors weights"
        raise CannotBeTrained(f"{folder} holds {kind}. {ORIGINAL_NEEDED}")


def refuse_another_kind(folder: Path, facts: dict) -> None:
    kinds = facts.get("architectures") or []
    if not any(str(kind).endswith(CHAT_MODEL_ENDING) for kind in kinds):
        raise CannotBeTrained(f"this is not a plain chat model ({', '.join(map(str, kinds)) or 'no kind named'}), so it can't be trained here")
    if facts.get("auto_map"):
        raise CannotBeTrained("this model needs program code from its own folder, which is never run here, so it can't be trained")
    templates = [(folder / name).read_text(encoding="utf-8", errors="replace") for name in TEMPLATE_FILES if (folder / name).is_file()]
    if not any("tools" in template for template in templates):
        raise CannotBeTrained("this model's chat template has no place for tools, so it can't learn tool calls")


def described(given: str) -> Model:
    folder = Path(given)
    if not folder.is_dir():
        raise CannotBeTrained(f"{given} is not a folder. A model of the engine, such as the main model, is packed for running and can't be "
                              f"trained. {ORIGINAL_NEEDED}")
    facts = read_config(folder)
    refuse_a_packed_folder(folder, facts)
    refuse_another_kind(folder, facts)
    files = sorted(folder.glob("*.safetensors"))
    tensors = [tensor for path in files for tensor in tensors_in(path).values()]
    if packed := sorted({kind for kind, _ in tensors if kind not in WHOLE_WEIGHT_TYPES}):
        raise CannotBeTrained(f"this model's weights are packed ({', '.join(packed)}) and can't be trained. {ORIGINAL_NEEDED}")
    weights = sum(count for _, count in tensors)
    if not 0 < weights <= MOST_WEIGHTS:
        raise CannotBeTrained(f"this model has {weights / 1e9:.1f} billion weights. Only small ones, up to {MOST_WEIGHTS / 1e9:.0f} billion, "
                              "can be trained on a 12 GB card")
    return Model(folder.resolve(), weights, tuple((path.name, path.stat().st_size, path.stat().st_mtime_ns) for path in files))
