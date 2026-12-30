import runpy
import sys
from types import SimpleNamespace

sys.path.insert(0, "server")

from note import note
from process.tools import held_keys, input_watch

input_watch.watch_here = lambda: SimpleNamespace(quiet_since=lambda moment: True, close=lambda: None)
held_keys.let_go = lambda: note("keys let go")
runpy.run_path("server/parts.py", run_name="__main__")
