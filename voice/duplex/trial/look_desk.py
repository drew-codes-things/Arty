import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "brain"))

import voice_talk  # noqa: E402

for line in sys.stdin:
    asked = json.loads(line)
    print(json.dumps(voice_talk.looked_at(asked["heard"], asked["said"], asked.get("earlier", []))), flush=True)
