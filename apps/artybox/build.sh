#!/usr/bin/env bash
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/site-check.sh"
source_dir="${ARTYBOX_SRC:-$here/../../../artybox}"
site="$here/site"

[ -f "$source_dir/package.json" ] || { echo "ArtyBox was not found at $source_dir. Set ARTYBOX_SRC to its folder." >&2; exit 1; }
[ -d "$source_dir/node_modules" ] || { echo "Run npm install in $source_dir first." >&2; exit 1; }

(cd "$source_dir" && ARTYBOX_BASE=/artybox/ VITE_ARTYBOX_HOSTED=1 npm run build)

[ -f "$source_dir/dist/index.html" ] || { echo "The build made no index.html." >&2; exit 1; }
forbidden="$(artybox_unpinned_file "$source_dir/dist" "$here/default-avatars.sha256")" || {
  echo "Part of $source_dir/dist could not be read, so it was not copied." >&2
  exit 1
}
if [ -n "$forbidden" ]; then
  echo "The build output holds a link, a config file or a character other than the pinned defaults, so it was not copied." >&2
  exit 1
fi

rm -rf "$site.new"
cp -r "$source_dir/dist" "$site.new"
rm -rf "$site"
mv "$site.new" "$site"
echo "ArtyBox built into $site"
