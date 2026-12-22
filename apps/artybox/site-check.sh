artybox_unpinned_file() {
  local site=$1 pins=$2 found file relative pinned actual
  found=$(find "$site" \( -type l -o -iname 'config.local.json' \) -print -quit) || return 2
  if [ -n "$found" ]; then
    printf '%s\n' "$found"
    return 0
  fi
  found=$(find "$site" \( -iname '*.vrm' -o -iname '*.vrma' \) -print) || return 2
  [ -n "$found" ] || return 0
  [ -f "$pins" ] || return 2
  while IFS= read -r file; do
    relative=${file#"$site"/}
    pinned=$(awk -v path="$relative" '$2 == path { print $1 }' "$pins")
    actual=$(sha256sum < "$file") || return 2
    if [ -z "$pinned" ] || [ "${actual%% *}" != "$pinned" ]; then
      printf '%s\n' "$file"
      return 0
    fi
  done <<< "$found"
  return 0
}
