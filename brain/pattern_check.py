import json
import re
import sys


def main() -> None:
    asked = json.load(sys.stdin)
    json.dump({"found": re.search(asked["pattern"], asked["text"]) is not None}, sys.stdout)


if __name__ == "__main__":
    main()
