import json
import os
import sys


def can_open(place: str) -> bool:
    try:
        if os.path.isdir(place):
            os.listdir(place)
        else:
            open(place, "rb").close()
    except OSError:
        return False
    return True


def look(own: str, places: list[str]) -> dict:
    return {"account": os.getuid() if hasattr(os, "getuid") else None, "reads_its_own": can_open(own),
            "opened": [place for place in places if can_open(place)]}


if __name__ == "__main__":
    print(json.dumps(look(sys.argv[1], sys.argv[2:])))
