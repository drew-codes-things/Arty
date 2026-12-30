import os
import selectors
import subprocess
import time

MOST_SECONDS = 5
MOST_BYTES = 4_000_000
MOST_MEMORY_KB = 500_000
CHUNK_BYTES = 1 << 16
START = f'ulimit -v {MOST_MEMORY_KB}; exec git --no-pager "$@"'
ENVIRONMENT = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",
               "GIT_ALLOW_PROTOCOL": "", "GIT_TRACE2": "0", "GIT_TRACE2_EVENT": "0", "GIT_TRACE2_PERF": "0"}
ONE_FILE_ONLY = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
WRONG_USE = 129
NOT_FOUND = 127
NO_REPOSITORY = b"fatal: not a git repository"
QUESTIONS = {"config": "what the settings are", "rev-parse": "where its folders and hooks lie", "worktree": "which worktrees there are"}
TOO_SLOW = "git took too long to answer"
TOO_LONG = "git's answer is too long"
TOO_OLD = "git is older than 2.36, the first version that can tell me this"
NOT_STARTED = "git could not be started there: {why}"
MISSING = "git: not found"
UNANSWERED = "git could not say {question}"
SETTINGS_OF_THE_MACHINE = "/etc/gitconfig"
SETTINGS_OF_THE_ACCOUNT = ("~/.config/git/config", "~/.gitconfig")


class GitFailed(Exception):
    pass


class NoRepository(GitFailed):
    pass


def settings_outside() -> list[str]:
    return [ENVIRONMENT.get("GIT_CONFIG_SYSTEM", SETTINGS_OF_THE_MACHINE), *map(os.path.expanduser, SETTINGS_OF_THE_ACCOUNT)]


def both_streams(process: subprocess.Popen, ends_at: float) -> tuple[bytes, bytes]:
    answer, errors = bytearray(), bytearray()
    with selectors.DefaultSelector() as streams:
        streams.register(process.stdout, selectors.EVENT_READ, answer)
        streams.register(process.stderr, selectors.EVENT_READ, errors)
        while streams.get_map():
            ready = streams.select(max(0, ends_at - time.monotonic()))
            if time.monotonic() >= ends_at:
                raise GitFailed(TOO_SLOW)
            for stream, _ in ready:
                if chunk := os.read(stream.fd, CHUNK_BYTES):
                    stream.data.extend(chunk)
                else:
                    streams.unregister(stream.fileobj)
            if len(answer) + len(errors) > MOST_BYTES:
                raise GitFailed(TOO_LONG)
    return bytes(answer), bytes(errors)


def ask(*words: str, git: str = os.devnull, place: str = os.sep, is_one_file_only: bool = False) -> bytes:
    environment = {**ENVIRONMENT, **(ONE_FILE_ONLY if is_one_file_only else {}), "HOME": os.path.expanduser("~"), "GIT_DIR": git, "GIT_WORK_TREE": place}
    ends_at = time.monotonic() + MOST_SECONDS
    try:
        with subprocess.Popen(["/bin/sh", "-c", START, "sh", *words], cwd=place, env=environment, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True) as process:
            try:
                answer, errors = both_streams(process, ends_at)
                status = process.wait(MOST_SECONDS)
            finally:
                process.kill()
    except subprocess.TimeoutExpired:
        raise GitFailed(TOO_SLOW) from None
    except OSError as error:
        raise GitFailed(NOT_STARTED.format(why=error.strerror)) from error
    if status == WRONG_USE:
        raise GitFailed(TOO_OLD)
    if status == NOT_FOUND:
        raise GitFailed(MISSING)
    if status or errors:
        failure = NoRepository if errors.startswith(NO_REPOSITORY) else GitFailed
        raise failure(UNANSWERED.format(question=QUESTIONS.get(words[0], words[0])))
    return answer
