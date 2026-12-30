#!/bin/sh
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python=/usr/bin/python3
if [ "$(uname -s)" = Darwin ]; then
  python=/Library/Frameworks/Python.framework/Versions/Current/bin/python3
  if ! [ -x "$python" ]; then
    echo "Python 3.12 or newer from python.org is needed, for everybody on this Mac. Install it first, then run this again." >&2
    exit 1
  fi
fi
if ! [ -x "$python" ]; then
  echo "Python 3.12 or newer is needed. Install it first, then run this again:" >&2
  echo "  Debian and Ubuntu: sudo apt install python3" >&2
  echo "  Fedora:            sudo dnf install python3" >&2
  exit 1
fi
if ! "$python" -I -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
  echo "This system's Python is older than 3.12. Use a newer release of your system, or Docker: docs/easy-install.md" >&2
  exit 1
fi
exec "$python" -IB "$here/arty_install.py" "$@"
