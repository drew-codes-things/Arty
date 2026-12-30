try:
    import fcntl
except ImportError:
    fcntl = None
    import msvcrt

BYTES_LOCKED = 1


def hold(handle, waits: bool = True) -> None:
    if fcntl is not None:
        fcntl.flock(handle, fcntl.LOCK_EX if waits else fcntl.LOCK_EX | fcntl.LOCK_NB)
        return
    handle.seek(0)
    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK if waits else msvcrt.LK_NBLCK, BYTES_LOCKED)
