import json
import os
import sys
from pathlib import Path

MODEL, UNREADABLE = ("home", "14b"), "odd-files"
THREE_MB = 3 * 1024 * 1024
STOPS_AT_ONCE = b"#!/bin/sh\necho made-up runtime stops here\nexit 3\n"
NORMAL_ANSWER = "from the normal runtime"
NORMAL_REPLIES = {"/v1/chat/completions": lambda _: {"json": {"choices": [
    {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": NORMAL_ANSWER}}]}}}


def catalogue_and_package(helpers) -> tuple[dict, bytes]:
    package = helpers.tarred({helpers.SERVER: STOPS_AT_ONCE, "filler": os.urandom(THREE_MB)}, mode=0o755)
    pinned = helpers.package_of(package, ".tar.gz")
    unpinned = {**pinned, "size_bytes": "needs pinning", "sha256": "needs pinning"}
    needs, memory = helpers.needs, "memory"
    entries = [
        helpers.entry_of(3, [needs("system", any_of=["linux"]), needs(memory, minimum_gb=16)], [pinned], helpers.LAUNCH,
                         display_name="Quick runtime", summary="faster answers on one kind of card",
                         licence="Apache-2.0", licence_notice="Quick runtime is under the Apache License 2.0 of its own project."),
        helpers.entry_of(2, [needs("driver", minimum={"linux": "580"})], [], helpers.LAUNCH, display_name="Odd runtime",
                         not_stated=["video memory", "disk"]),
        helpers.entry_of(4, [needs(memory, minimum_gb=512), needs("system", any_of=["linux"])], [unpinned], helpers.LAUNCH,
                         display_name="Big runtime"),
        helpers.entry_of(5, [needs("system", any_of=["linux"])], [unpinned], helpers.LAUNCH, display_name="Later runtime"),
        helpers.entry_of(6, [needs("system", any_of=["linux"])], [pinned], helpers.LAUNCH, display_name="Other runtime",
                         reads=[UNREADABLE])]
    return {entry.id: entry for entry in entries}, package


def main(engine_copy: Path, folder: Path, is_on: bool) -> None:
    os.umask(0o022)
    sys.path[:0] = [str(engine_copy), str(engine_copy / "tests")]
    import engine_harness
    import extra_helpers
    import fake_store
    from arty_engine.extras import ExtraRuntimes
    from arty_engine.processgroup import ProcessGroup

    catalogue, package = catalogue_and_package(extra_helpers)
    fake_store.add_model(folder / "other", *MODEL, fake_store.QWEN3, {"blk.0.w": (10, 10)}, template=fake_store.GO_TEMPLATE)
    running = engine_harness.RunningEngine(folder, NORMAL_REPLIES, extra_runtimes=is_on, runner_binary=str(folder / "runtime" / "server"))
    pool = running.engine.pool
    pool.extras = ExtraRuntimes(running.config, catalogue, reader=lambda _: extra_helpers.machine(driver=""), marks=tuple,
                                opener=extra_helpers.Served(package))
    pool.extra_launcher = ProcessGroup
    print(json.dumps({"address": running.url}), flush=True)
    sys.stdin.read()
    running.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3] == "on")
