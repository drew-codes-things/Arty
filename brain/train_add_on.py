import argparse
import contextlib
import hashlib
import importlib.util
import json
import math
import os
import random
import secrets
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import job_gate
import lesson_files
import settings
import trainable_model
from trainable_model import GIB

LIBRARY = ("torch", "transformers", "peft")
LIBRARY_HELP = "docs/learning-from-failures.md says how to install it in a folder of its own"
CARD_SPARE = 3 * GIB
MEMORY_SPARE = 2 * GIB
FREE_DISK = 5 * GIB
MIB = 1024 ** 2
CARD_QUERY = ("nvidia-smi", "--query-gpu=index,name,memory.total,memory.free", "--format=csv,noheader,nounits")
CARD_SECONDS = 20
ROUNDS = 3
TASKS_PER_STEP = 4
STEPS_PER_SAVE = 5
SAVES_KEPT = 2
ORDER_SEED = 156
SAVE_PREFIX, UNFINISHED_SUFFIX = "save-", ".writing"
PROGRESS_FILE, ADD_ON_FOLDER = "progress.json", "add-on"
STAYS_OFFLINE = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
                 "DO_NOT_TRACK": "1", "WANDB_MODE": "disabled"}
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
REFUSED, FAILED, STOPPED = 2, 1, 130


class NotStarted(ValueError):
    pass


class TrainingFailed(RuntimeError):
    pass


class Card(NamedTuple):
    index: str
    name: str
    total: int
    free: int


class Run(NamedTuple):
    out: Path
    mark: dict


def cards() -> list[Card]:
    try:
        listed = subprocess.run(CARD_QUERY, capture_output=True, text=True, timeout=CARD_SECONDS, check=True).stdout
        rows = [[cell.strip() for cell in line.split(",")] for line in listed.splitlines() if line.strip()]
        return [Card(index, name, int(total) * MIB, int(free) * MIB) for index, name, total, free in rows]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def free_memory(meminfo: Path = Path("/proc/meminfo")) -> int:
    for line in meminfo.read_text(encoding="ascii").splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) * 1024
    return 0


def free_disk(out: Path) -> int:
    folder = out.absolute()
    while not folder.exists():
        folder = folder.parent
    return shutil.disk_usage(folder).free


def missing_library() -> list[str]:
    return [name for name in LIBRARY if importlib.util.find_spec(name) is None]


def in_gib(size: int) -> str:
    return f"{size / GIB:.1f} GB"


def card_problem(model: trainable_model.Model, found: list[Card]) -> str:
    needed = model.bytes_loaded + CARD_SPARE
    if not found:
        return "no NVIDIA card answers here (nvidia-smi), and training needs one"
    best = max(found, key=lambda card: card.free)
    if best.total < needed:
        return f"the card ({best.name}) has {in_gib(best.total)}, and this model needs about {in_gib(needed)}"
    if best.free < needed:
        return (f"only {in_gib(best.free)} of the card ({best.name}) is free, and this model needs about {in_gib(needed)}. "
                "Unload the engine's models first")
    return ""


def machine_problems(model: trainable_model.Model, out: Path, lock: Path) -> list[str]:
    needed = model.bytes_loaded + MEMORY_SPARE
    memory, disk, missing = free_memory(), free_disk(out), missing_library()
    return [problem for problem in (
        card_problem(model, cards()),
        f"only {in_gib(memory)} of memory is free, and loading this model needs about {in_gib(needed)}" if memory < needed else "",
        f"only {in_gib(disk)} of disk is free where {out} goes, and training needs {in_gib(FREE_DISK)}" if disk < FREE_DISK else "",
        f"the training library is not installed ({', '.join(missing)}); {LIBRARY_HELP}" if missing else "",
        f"the GPU is reserved for other work ({lock})" if job_gate.lock_is_held(lock) else "") if problem]


def usual_lock() -> Path:
    try:
        config = json.loads(Path(settings.CONFIG_FILE).read_text(encoding="utf-8"))
        return job_gate.GpuGate.from_settings(config.get("jobs") or {}).lock_file
    except FileNotFoundError:
        return job_gate.GpuGate.from_settings({}).lock_file
    except (OSError, ValueError, AttributeError) as error:
        raise NotStarted(f"{settings.CONFIG_FILE} can't be read ({type(error).__name__}), so the file that reserves the card is not known. "
                         "Name it with --gpu-lock") from None


@contextlib.contextmanager
def reserved_card(lock: Path):
    try:
        with open(lock, "x", encoding="utf-8") as handle:
            handle.write(f"{job_gate.OWN_AI_OWNER} pid={os.getpid()} tool add-on\n")
    except FileExistsError:
        raise NotStarted(f"the GPU was just reserved for other work ({lock})") from None
    except OSError as error:
        raise NotStarted(f"the GPU can't be reserved: {lock} can't be written ({type(error).__name__})") from None
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


class StopRequest:
    def __init__(self):
        self.is_set = False

    def ask(self, *_) -> None:
        if not self.is_set:
            print("stopping after this step; the progress is saved first", file=sys.stderr, flush=True)
        self.is_set = True


@contextlib.contextmanager
def stop_on_signals(stop: StopRequest):
    before = {number: signal.signal(number, stop.ask) for number in STOP_SIGNALS}
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def steps_of(lessons: list[dict]) -> list[list[dict]]:
    order = random.Random(ORDER_SEED)
    return [mixed[start:start + TASKS_PER_STEP] for mixed in (order.sample(lessons, len(lessons)) for _ in range(ROUNDS))
            for start in range(0, len(mixed), TASKS_PER_STEP)]


def run_mark(model: trainable_model.Model, manifest: dict) -> dict:
    plan = json.dumps([model.fingerprint, ROUNDS, TASKS_PER_STEP, ORDER_SEED])
    return {"model": str(model.folder), "plan": hashlib.sha256(plan.encode()).hexdigest(),
            "training": manifest["training"]["sha256"], "held_back": manifest["held_back"]["sha256"]}


def saves(out: Path) -> list[Path]:
    return sorted(path for path in out.glob(f"{SAVE_PREFIX}*") if not path.name.endswith(UNFINISHED_SUFFIX))


def last_save(run: Run) -> tuple[Path | None, int]:
    found = saves(run.out)
    if not found:
        return None, 0
    try:
        progress = json.loads((found[-1] / PROGRESS_FILE).read_text(encoding="utf-8"))
        mark, step = progress["run"], int(progress["step"])
    except (OSError, ValueError, KeyError, TypeError):
        raise NotStarted(f"the saved progress in {found[-1]} can't be read. Remove that folder to go on from the one before it") from None
    if mark != run.mark:
        raise NotStarted(f"{run.out} holds the progress of another model or export. Give another folder with --out")
    return found[-1], step


def save(trainer, run: Run, step: int) -> None:
    target = run.out / f"{SAVE_PREFIX}{step:06d}"
    unfinished = target.with_name(target.name + UNFINISHED_SUFFIX)
    shutil.rmtree(unfinished, ignore_errors=True)
    lesson_files.private_folder(unfinished)
    trainer.save(unfinished)
    lesson_files.write_json(unfinished / PROGRESS_FILE, {"run": run.mark, "step": step})
    shutil.rmtree(target, ignore_errors=True)
    os.replace(unfinished, target)
    for older in saves(run.out)[:-SAVES_KEPT]:
        shutil.rmtree(older)


def learned(trainer, batch: list[dict], step: int) -> float:
    loss = trainer.learn(batch)
    if not math.isfinite(loss):
        raise TrainingFailed(f"the numbers ran away at step {step}, so this run is no good. Start again with another --out")
    return loss


def finish(trainer, run: Run, steps: int) -> None:
    folder = lesson_files.private_folder(run.out / ADD_ON_FOLDER)
    trainer.save_add_on(folder)
    lesson_files.write_json(run.out / lesson_files.ADD_ON_FILE, {"id": secrets.token_hex(8), "run": run.mark, "steps": steps})


def train(trainer, lessons: list[dict], run: Run, stop: StopRequest) -> bool:
    unfit = trainer.unfit(lessons)
    for lesson_id, reason in unfit.items():
        print(f"left out {lesson_id}: {reason}")
    steps = steps_of([lesson for lesson in lessons if lesson["id"] not in unfit])
    if not steps:
        raise NotStarted("none of the tasks fits this model")
    saved, done = last_save(run)
    if saved:
        trainer.restore(saved)
        print(f"going on after step {done} of {len(steps)}")
    kept = done
    for step, batch in enumerate(steps[done:], done + 1):
        if stop.is_set:
            break
        print(f"step {step} of {len(steps)}, loss {learned(trainer, batch, step):.4f}", flush=True)
        done = step
        if step % STEPS_PER_SAVE == 0:
            save(trainer, run, step)
            kept = step
    if done != kept:
        save(trainer, run, done)
    if done < len(steps):
        return False
    finish(trainer, run, done)
    return True


def lora_trainer(model: trainable_model.Model):
    import add_on_trainer

    return add_on_trainer.LoraTrainer(model.folder)


def use_the_freest_card() -> None:
    os.environ["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
    os.environ["CUDA_VISIBLE_DEVICES"] = max(cards(), key=lambda card: card.free).index


def prepared(options) -> tuple[trainable_model.Model, list[dict], Run]:
    model = trainable_model.described(options.model)
    manifest, lessons, _ = lesson_files.read_export(options.export)
    options.gpu_lock = options.gpu_lock or usual_lock()
    if problems := list(filter(None, (lesson_files.folder_problem(options.out), *machine_problems(model, options.out, options.gpu_lock)))):
        raise NotStarted("\n".join(problems))
    return model, lessons, Run(options.out, run_mark(model, manifest))


def is_finished(run: Run) -> bool:
    try:
        return json.loads((run.out / lesson_files.ADD_ON_FILE).read_text(encoding="utf-8"))["run"] == run.mark
    except (OSError, ValueError, KeyError, TypeError):
        return False


def trained(options, make_trainer) -> int:
    model, lessons, run = prepared(options)
    if options.command == "check":
        print(f"ready: {model.weights / 1e9:.1f} billion weights, {len(lessons)} tasks to learn from. Nothing was started")
        return 0
    if is_finished(run):
        print(f"already done: {run.out / ADD_ON_FOLDER}")
        return 0
    last_save(run)
    os.environ.update(STAYS_OFFLINE)
    use_the_freest_card()
    lesson_files.chosen_folder(run.out)
    stop = StopRequest()
    with reserved_card(options.gpu_lock), stop_on_signals(stop):
        is_done = train(make_trainer(model), lessons, run, stop)
    if not is_done:
        print("stopped. Run the same command to go on from the last save", file=sys.stderr)
        return STOPPED
    print(f"wrote {run.out / ADD_ON_FOLDER}. It is not in use: score it first, see docs/learning-from-failures.md")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description="Trains a small tool-calling add-on for a small model on this computer's own card. Started by hand.")
    commands = top.add_subparsers(dest="command", required=True)
    for name, words in (("check", "say whether training could start, and start nothing"), ("train", "train, or go on after a stop")):
        command = commands.add_parser(name, help=words)
        command.add_argument("--model", required=True, help="the folder with the model's original weights")
        command.add_argument("--export", type=Path, required=True, help="the folder failure_lessons.py export wrote")
        command.add_argument("--out", type=Path, required=True, help="the folder for the progress and the add-on")
        command.add_argument("--gpu-lock", type=Path, help="the file that reserves the card, if not the one of the other jobs")
    return top


def main(arguments=None, make_trainer=lora_trainer) -> int:
    options = parser().parse_args(arguments)
    try:
        return trained(options, make_trainer)
    except (NotStarted, trainable_model.CannotBeTrained, lesson_files.UnusableExport, lesson_files.UnusableFolder) as refusal:
        print(refusal, file=sys.stderr)
        return REFUSED
    except TrainingFailed as failure:
        print(failure, file=sys.stderr)
        return FAILED
    except Exception as error:  # noqa: BLE001
        print(f"training stopped: {type(error).__name__}: {error}\nRun the same command to go on from the last save", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
