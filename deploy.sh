#!/bin/bash
# The live main model and the ai-toolless setting in brain.json are kept, so changes made on the server survive a deploy.
set -euo pipefail
cd "$(dirname "$0")"
if [ -f brain/local_addon/deploy.sh ]; then
  echo "when both changed, deploy the add-on first (brain/local_addon/deploy.sh), then the brain (deploy.sh) straight after it: a new brain with an old add-on fails every chat, while an old brain with a new add-on only makes the add-on's own models wait"
fi
HOSTS_FILE=${ARTY_HOSTS_FILE:-./hosts.env}
if [ -f "$HOSTS_FILE" ]; then
  . "$HOSTS_FILE"
fi
PROXMOX=${PROXMOX:-proxmox}
CT=${CT:-104}
DESKTOP=${DESKTOP:-ai@${DESKTOP_ADDRESS:?set DESKTOP_ADDRESS, see hosts.env.example}}
PUFFER_DIR=${PUFFER_DIR:-}
PUFFER_CT=${PUFFER_CT:-100}
PUFFER_UID=${PUFFER_UID:-100000}
YT_DLP_VERSION=${YT_DLP_VERSION:-}
case "$PUFFER_CT$PUFFER_UID$YT_DLP_VERSION" in
  *[!0-9.]*) echo "PUFFER_CT, PUFFER_UID and YT_DLP_VERSION may only hold digits and dots" >&2; exit 1 ;;
esac
PINNED_DESKTOP_KEY=desktop_known_hosts
[ -s "$PINNED_DESKTOP_KEY" ] || { echo "no pinned desktop host key: run bin/pin-desktop-host-key first" >&2; exit 1; }
ARTYBOX_SITE_DIR=${ARTYBOX_SITE_DIR:-apps/artybox/site}
ARTYBOX_VRM_FILE=${ARTYBOX_VRM_FILE:-}
ARTYBOX_VRM_DIR=${ARTYBOX_VRM_DIR:-}
ARTYBOX_PINS_FILE=${ARTYBOX_PINS_FILE:-apps/artybox/default-avatars.sha256}
ARTYBOX_MAX_VRM_BYTES=$((64 * 1024 * 1024))
ARTYBOX_MAX_FOLDER_VRM_BYTES=$((256 * 1024 * 1024))
ARTYBOX_MAX_CHARACTERS=200
ARTYBOX_MAX_MANIFEST_BYTES=$((1024 * 1024))
ARTYBOX_MAX_FOLDER_TOTAL_BYTES=$((4 * 1024 * 1024 * 1024))
. apps/artybox/site-check.sh
if [ -d "$ARTYBOX_SITE_DIR" ]; then
  [ -f "$ARTYBOX_SITE_DIR/index.html" ] || { echo "$ARTYBOX_SITE_DIR has no index.html: build it with apps/artybox/build.sh, nothing was deployed" >&2; exit 1; }
  not_for_anyone=$(artybox_unpinned_file "$ARTYBOX_SITE_DIR" "$ARTYBOX_PINS_FILE") \
    || { echo "part of $ARTYBOX_SITE_DIR could not be read, nothing was deployed" >&2; exit 1; }
  [ -z "$not_for_anyone" ] || { echo "$ARTYBOX_SITE_DIR holds a link, a character or a config file, which /artybox/ would serve without a key: nothing was deployed" >&2; exit 1; }
else
  echo "ArtyBox is not built ($ARTYBOX_SITE_DIR), so /artybox/ is left as it is on the server"
fi
if [ -n "$ARTYBOX_VRM_FILE" ]; then
  case "$ARTYBOX_VRM_FILE" in
    *.[vV][rR][mM]) ;;
    *) echo "ARTYBOX_VRM_FILE must name a .vrm file, nothing was deployed" >&2; exit 1 ;;
  esac
  [ -f "$ARTYBOX_VRM_FILE" ] && [ ! -L "$ARTYBOX_VRM_FILE" ] || { echo "ARTYBOX_VRM_FILE is not a plain file, nothing was deployed" >&2; exit 1; }
  [ "$(stat -c %s "$ARTYBOX_VRM_FILE")" -le "$ARTYBOX_MAX_VRM_BYTES" ] || { echo "ARTYBOX_VRM_FILE is over 64 MB, which the brain refuses to serve: nothing was deployed" >&2; exit 1; }
fi
artybox_characters=()
artybox_items=()
artybox_characters_manifest=""
artybox_characters_bytes=0
if [ -n "$ARTYBOX_VRM_DIR" ]; then
  [ -d "$ARTYBOX_VRM_DIR" ] && [ ! -L "$ARTYBOX_VRM_DIR" ] || { echo "ARTYBOX_VRM_DIR is not a plain folder, nothing was deployed" >&2; exit 1; }
  listed=$(find "$ARTYBOX_VRM_DIR" -mindepth 1 -maxdepth 1 ! -name '.*' \( -iname '*.vrm' -o -iname '*.glb' -o -iname '*.vrma' \) -print) || { echo "ARTYBOX_VRM_DIR could not be read, nothing was deployed" >&2; exit 1; }
  while IFS= read -r character; do
    [ -n "$character" ] || continue
    name=${character##*/}
    [[ $name =~ ^[A-Za-z0-9][A-Za-z0-9._\ -]*\.([vV][rR][mM][aA]?|[gG][lL][bB])$ ]] || { echo "ARTYBOX_VRM_DIR holds $name: names of characters, items and animations may only use letters, digits, spaces and . _ -, nothing was deployed" >&2; exit 1; }
    [ -f "$character" ] && [ ! -L "$character" ] || { echo "ARTYBOX_VRM_DIR holds $name, which is not a plain file, nothing was deployed" >&2; exit 1; }
    size=$(stat -c %s "$character")
    if [ "$size" -gt "$ARTYBOX_MAX_FOLDER_VRM_BYTES" ]; then
      echo "ArtyBox file $name is $size bytes, too big for the 256 MB limit, so it was left out"
      continue
    fi
    case "$name" in
      *.[vV][rR][mM]) artybox_characters+=("$character") ;;
      *) artybox_items+=("$character") ;;
    esac
    artybox_characters_bytes=$((artybox_characters_bytes + size))
  done <<< "$listed"
  [ "$artybox_characters_bytes" -le "$ARTYBOX_MAX_FOLDER_TOTAL_BYTES" ] || { echo "ARTYBOX_VRM_DIR holds $artybox_characters_bytes bytes of characters, items and animations, over the 4 GiB limit for all characters together, nothing was deployed" >&2; exit 1; }
  [ "${#artybox_characters[@]}" -gt 0 ] || { echo "ARTYBOX_VRM_DIR holds no .vrm file small enough to serve, nothing was deployed" >&2; exit 1; }
  [ "${#artybox_characters[@]}" -le "$ARTYBOX_MAX_CHARACTERS" ] || { echo "ARTYBOX_VRM_DIR holds more than $ARTYBOX_MAX_CHARACTERS characters, nothing was deployed" >&2; exit 1; }
  [ "${#artybox_items[@]}" -le "$ARTYBOX_MAX_CHARACTERS" ] || { echo "ARTYBOX_VRM_DIR holds more than $ARTYBOX_MAX_CHARACTERS wardrobe items and animations, nothing was deployed" >&2; exit 1; }
  manifest="$ARTYBOX_VRM_DIR/artybox-addons.json"
  if [ -e "$manifest" ] || [ -L "$manifest" ]; then
    [ -f "$manifest" ] && [ ! -L "$manifest" ] || { echo "ARTYBOX_VRM_DIR artybox-addons.json is not a plain file, nothing was deployed" >&2; exit 1; }
    [ "$(stat -c %s "$manifest")" -le "$ARTYBOX_MAX_MANIFEST_BYTES" ] || { echo "ARTYBOX_VRM_DIR artybox-addons.json is over 1 MB, nothing was deployed" >&2; exit 1; }
    artybox_characters_manifest=$manifest
  fi
  echo "ArtyBox: ${#artybox_characters[@]} characters and ${#artybox_items[@]} wardrobe items and animations go to /srv/ai/artybox/characters, in place of what is there"
fi
ARTY_DISCORD_ID=${ARTY_DISCORD_ID:-}
ARTY_TELEGRAM_ID=${ARTY_TELEGRAM_ID:-}
ARTY_WHATSAPP_ID=${ARTY_WHATSAPP_ID:-}
case "$ARTY_DISCORD_ID$ARTY_TELEGRAM_ID$ARTY_WHATSAPP_ID" in
  *[!A-Za-z0-9_-]*) echo "ARTY_DISCORD_ID, ARTY_TELEGRAM_ID and ARTY_WHATSAPP_ID may only hold letters, digits and _ -, without a space: nothing was deployed" >&2; exit 1 ;;
esac
if [ -n "$ARTY_DISCORD_ID$ARTY_TELEGRAM_ID$ARTY_WHATSAPP_ID" ]; then
  [ -n "$PUFFER_DIR" ] || { echo "set PUFFER_DIR (PufferPanel's servers folder on the Proxmox host) to deploy the chat bots, see hosts.env.example" >&2; exit 1; }
  case "$PUFFER_DIR" in
    /*) ;;
    *) echo "PUFFER_DIR must be an absolute path" >&2; exit 1 ;;
  esac
  case "$PUFFER_DIR" in
    *[!A-Za-z0-9/._-]*) echo "PUFFER_DIR may only hold letters, digits and / . _ -" >&2; exit 1 ;;
  esac
fi
own_app_origin() {
  case "$2" in
    "") ;;
    https://*/*|*[!A-Za-z0-9.:/-]*) echo "$1 must be https://<host> with nothing after the host" >&2; exit 1 ;;
    https://?*) ;;
    *) echo "$1 must be https://<host> with nothing after the host" >&2; exit 1 ;;
  esac
  printf '%s' "$2"
}
refuse_a_part_host() {
  local host=${2#https://}
  host=${host%%:*}
  case "$host" in
    .*|*.|*..*|"") ;;
    *.*) return 0 ;;
  esac
  echo "$1 must name a whole host with a dot, such as https://home.example (no leading or trailing dot, no empty part, not a single word): $2" >&2
  exit 1
}
drive_origin=$(own_app_origin DRIVE_ADDRESS "${DRIVE_ADDRESS:-}")
calendar_origin=$(own_app_origin CALENDAR_ADDRESS "${CALENDAR_ADDRESS:-}")
starfire_origin=$(own_app_origin STARFIRE_ADDRESS "${STARFIRE_ADDRESS:-}")
arty_site_origin=$(own_app_origin ARTY_SITE_ADDRESS "${ARTY_SITE_ADDRESS:-}")
read -r -a more_own_app_addresses <<< "${OWN_APP_ADDRESSES:-}"
more_own_app_origins=()
more_own_apps=""
for address in "${more_own_app_addresses[@]}"; do
  origin=$(own_app_origin OWN_APP_ADDRESSES "$address")
  refuse_a_part_host OWN_APP_ADDRESSES "$origin"
  more_own_app_origins+=("$origin")
  more_own_apps+=$(printf ', "private_host_%d": "%s"' "${#more_own_app_origins[@]}" "$origin")
done
own_apps=$(printf '{"drive": "%s", "calendar": "%s", "starfire": "%s"%s}\n' "$drive_origin" "$calendar_origin" "$starfire_origin" "$more_own_apps")
own_app_hosts=$(printf '%s\n' "$drive_origin" "$calendar_origin" "$starfire_origin" "${more_own_app_origins[@]}" | sed -e 's#^https://##' -e 's#:[0-9]*$##' | grep . || true)
if [ -n "$own_app_hosts" ]; then
  cookie_rows=$(ssh "$DESKTOP" python3 -I - $own_app_hosts < arty-pc/own-app-cookie-rows) \
    || { echo "couldn't count the own app cookies in Arty's browser profile on the desktop, so nothing was deployed" >&2; exit 1; }
  if [ "$cookie_rows" != 0 ]; then
    echo "Arty's browser profile (~/.browser-profile) on the desktop holds ${cookie_rows:-unknown} cookie rows for an own app or its parent domain: remove them before deploying, so Arty's browser can't act as you in your own apps" >&2
    exit 1
  fi
fi
. bin/deploy-lock
take_the_deploy_lock
bundle=$(mktemp --suffix=.tgz)
own_apps_folder=$(mktemp -d)
trap 'rm -f "$bundle"; rm -rf "$own_apps_folder"' EXIT
printf '%s\n' "$own_apps" > "$own_apps_folder/own-apps.json"
add_on_home_owned=brain/local_addon/home-owned-settings.txt
: > "$own_apps_folder/home-owned-extra.txt"
if [ -f "$add_on_home_owned" ]; then grep . "$add_on_home_owned" > "$own_apps_folder/home-owned-extra.txt" || true; fi
add_on_drop_in=brain/local_addon/own-account-add-on.conf
: > "$own_apps_folder/own-account-add-on.conf"
if [ -f "$add_on_drop_in" ]; then cp "$add_on_drop_in" "$own_apps_folder/own-account-add-on.conf"; fi
artybox_parts=()
if [ -d "$ARTYBOX_SITE_DIR" ]; then
  cp -r "$ARTYBOX_SITE_DIR" "$own_apps_folder/artybox-site"
  artybox_parts+=(artybox-site)
fi
if [ -n "$ARTYBOX_VRM_FILE" ]; then
  cp "$ARTYBOX_VRM_FILE" "$own_apps_folder/artybox-character.vrm"
  artybox_parts+=(artybox-character.vrm)
fi
if [ "${#artybox_characters[@]}" -gt 0 ]; then
  mkdir "$own_apps_folder/artybox-characters"
  cp -- "${artybox_characters[@]}" "${artybox_items[@]}" "$own_apps_folder/artybox-characters/"
  [ -z "$artybox_characters_manifest" ] || cp -- "$artybox_characters_manifest" "$own_apps_folder/artybox-characters/artybox-addons.json"
  artybox_parts+=(artybox-characters)
fi
tar czf "$bundle" --exclude=services/arty-desktop-egress.service --exclude='mcp/test_*.py' brain/*.py brain/persona.md brain/system-prompt.md brain/safety-prompt.md brain/brain.json brain/crisis-examples.txt \
  mcp/*.py mcp/tool-hub.json hub/tool_hub.py hub/web_host.py hub/secret_scrub.py hub/sight_risk.py hub/public_proxy.py hub/key_proxy.py hub/tool_account.py "$PINNED_DESKTOP_KEY" bin/ai-pull bin/ai-models bin/ai-use bin/ai-toolless bin/ai-app-settings bin/ai-engine-lib bin/arty-backup bin/arty-remote-access bin/arty-key-proxy bin/arty-own-account bin/arty-settings-file services/own-account/*.conf services/*.service \
  services/*.timer services/*.socket doclib/*.py doclib/retrieval_set.json \
  apps/start/*.html apps/start/*.js apps/start/*.css apps/start/*.txt apps/authorise/index.html apps/authorise/authorise.js apps/authorise/authorise.css -C "$own_apps_folder" own-apps.json home-owned-extra.txt own-account-add-on.conf "${artybox_parts[@]}"
remote_bundle=$(ssh "$PROXMOX" mktemp --suffix=.tgz)
[[ $remote_bundle =~ ^/tmp/tmp\.[A-Za-z0-9]+\.tgz$ ]] || { echo "unexpected temporary path on $PROXMOX: $remote_bundle" >&2; exit 1; }
scp -q "$bundle" "$PROXMOX:$remote_bundle"
ssh "$PROXMOX" bash -s -- "$CT" "$remote_bundle" <<'REMOTE'
set -euo pipefail
exec 8>>/run/arty-deploy-install.lock
flock -n 8 || { rm -f "$2"; echo "another deploy is installing right now, so nothing was installed. Wait until it has ended and deploy again" >&2; exit 1; }
pct push "$1" "$2" /root/ai-deploy.tgz
rm -f "$2"
pct exec "$1" -- bash -c 'set -e
[ ! -e /var/backups/arty-own-account/now/unfinished ] || { echo "deploy stopped before installing anything: a change of the account the brain runs as is unfinished. In the container, run arty-own-account --undo to go back to root or arty-own-account --apply to give it its own account, and deploy again" >&2; exit 1; }
[ -x /opt/ai-hub/bin/python ] || { echo "the tool hub needs its venv first: python3 -m venv /opt/ai-hub && /opt/ai-hub/bin/pip install mcp==2.3.0" >&2; exit 1; }
cd /root && rm -rf deploy && mkdir deploy && tar xzf ai-deploy.tgz -C deploy && rm ai-deploy.tgz
home_owned=".model, .allow_toolless_models, .arty_models, .coding_model, .vision_model, .audio_model, .helper_models, .solo_models, .model_strengths, .model_labels, .model_aliases, .model_windows.num_ctx, .agent_options.models, .manual_rpc_models, .site_grading.enabled, .check_up_after_update, .wake_pc"
extra_home_owned=deploy/home-owned-extra.txt
if [ -s "$extra_home_owned" ]; then
  ! LC_ALL=C grep -aqvxE "\.[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*" "$extra_home_owned" || { echo "deploy stopped before installing anything: $extra_home_owned has a line that is not a setting path such as .name or .name.part" >&2; exit 1; }
  guarded=$(LC_ALL=C grep -aiE "unrestricted|approv|permission|secur|safety|tool|hidden|allow|auth|token|secret|password|key" "$extra_home_owned" | paste -sd" " || true)
  [ -z "$guarded" ] || { echo "deploy stopped before installing anything: $extra_home_owned may only keep model settings, not $guarded" >&2; exit 1; }
  not_models=$(LC_ALL=C grep -avxE "(\.[A-Za-z_][A-Za-z0-9_]*)*\.([A-Za-z0-9_]*_)?(models?|roles|exclude)" "$extra_home_owned" | paste -sd" " || true)
  [ -z "$not_models" ] || { echo "deploy stopped before installing anything: $extra_home_owned may only keep paths ending in models, model, roles or exclude, not $not_models" >&2; exit 1; }
  echo "brain.json: the add-on keeps these live values too: $(paste -sd" " "$extra_home_owned")"
  home_owned="$home_owned, $(paste -sd, "$extra_home_owned")"
fi
settings_folder=/srv/ai/brain/live-settings
settings_for_root=/srv/ai/brain/brain.json.for-root
live_settings=/srv/ai/brain/brain.json
if [ -e "$settings_folder/brain.json" ] || [ -L "$settings_folder/brain.json" ]; then live_settings=$settings_folder/brain.json; fi
if [ "$live_settings" = "$settings_folder/brain.json" ] && [ -L "$live_settings" ]; then echo "deploy stopped before installing anything: $live_settings is a link, not the settings file" >&2; exit 1; fi
settings_file() { python3 -I deploy/bin/arty-settings-file "$@"; }
command -v jq >/dev/null || { echo "deploy stopped before installing anything: jq is needed to merge $live_settings (apt install -y jq)" >&2; exit 1; }
exec 9<"${live_settings%/*}"
flock -w 20 9 || { echo "deploy stopped before installing anything: another program is changing $live_settings. Deploy again in a moment" >&2; exit 1; }
if [ -e "$live_settings" ]; then
  live_copy=deploy/live-brain.json
  settings_file read "$live_settings" > "$live_copy"
  jq -e "type == \"object\"" "$live_copy" >/dev/null || { echo "deploy stopped before installing anything: $live_settings is not a JSON object, so it can not be merged. Fix it (or move it away to install the repo file) and deploy again" >&2; exit 1; }
  settings_file save --lock-held --mode "$(stat -c %a "$live_settings")" "$live_settings.before-deploy" < "$live_copy"
  merged_with() { jq --slurpfile live "$1" "\$live[0] as \$kept | reduce ([path($home_owned)][] | select(. as \$at | (try (\$kept | getpath(\$at)) catch null) != null)) as \$at (\$kept * .; setpath(\$at; [getpath(\$at), (\$kept | getpath(\$at))] | if map(type) == [\"object\", \"object\"] then .[0] * .[1] else .[1] end)) | (\$kept.exact_name_words) as \$live_words | if (\$live_words | type) == \"array\" and (.exact_name_words | type) == \"array\" then .exact_name_words = \$live_words + (.exact_name_words - \$live_words) else . end" deploy/brain/brain.json; }
  merged_with "$live_copy" > deploy/brain/brain.json.merged
  if [ -e "$settings_for_root" ]; then merged_with "$settings_for_root" > deploy/settings-for-root.json; fi
  reverted=$(jq -r --slurpfile merged deploy/brain/brain.json.merged ". as \$live | \$merged[0] as \$now | def reverted(\$p): (\$live | getpath(\$p)) as \$was | (\$now | getpath(\$p)) as \$is | if (\$was | type) == \"object\" and (\$is | type) == \"object\" then (\$was | keys_unsorted[]) as \$k | reverted(\$p + [\$k]) elif \$was != \$is then \"  \\(\$p | map(tostring) | join(\".\")): \\(\$was | tojson) -> \\(\$is | tojson)\" else empty end; reverted([])" "$live_copy")
  [ -z "$reverted" ] || printf "%s\n%s\n" "brain.json: these live values now take the repo value (the old file is $live_settings.before-deploy):" "$reverted"
  mv deploy/brain/brain.json.merged deploy/brain/brain.json
fi
if [ "$live_settings" = "$settings_folder/brain.json" ]; then
  settings_file save --lock-held --mode 600 "$live_settings" < deploy/brain/brain.json
  if [ -e "$settings_for_root" ]; then settings_file save --lock-held --mode 600 "$settings_for_root" < deploy/settings-for-root.json; fi
  rm deploy/brain/brain.json
fi
install -m 644 deploy/brain/* /srv/ai/brain/
exec 9<&-
install -m 644 deploy/own-apps.json /srv/ai/brain/own-apps.json
mkdir -p /srv/ai/brain/state
install -d -m 700 /srv/ai/backups
install -m 644 deploy/mcp/* /srv/ai/mcp/
install -d /srv/ai/hub
install -m 644 deploy/hub/tool_hub.py deploy/hub/web_host.py deploy/hub/secret_scrub.py deploy/hub/sight_risk.py deploy/hub/public_proxy.py deploy/hub/key_proxy.py deploy/hub/tool_account.py /srv/ai/hub/
install -m 644 deploy/desktop_known_hosts /srv/ai/mcp/workspace_known_hosts
install -m 755 deploy/bin/* /usr/local/bin/
chmod 644 /usr/local/bin/ai-engine-lib
install -m 644 deploy/services/*.service deploy/services/*.socket deploy/services/*.timer /etc/systemd/system/
install -d -m 755 /usr/local/share/arty/own-account
install -m 644 deploy/services/own-account/*.conf /usr/local/share/arty/own-account/
if [ -f /etc/systemd/system/brain.service.d/90-own-account.conf ]; then
  for drop_in in deploy/services/own-account/*.conf; do
    unit=$(basename "$drop_in" .conf)
    install -d -m 755 "/etc/systemd/system/$unit.d"
    install -m 644 "$drop_in" "/etc/systemd/system/$unit.d/90-own-account.conf"
  done
  if [ -s deploy/own-account-add-on.conf ]; then install -m 644 deploy/own-account-add-on.conf /etc/systemd/system/brain.service.d/91-own-account-add-on.conf; fi
fi
install -d /srv/ai/doclib /srv/ai/docs-library
install -m 644 deploy/doclib/*.py deploy/doclib/retrieval_set.json /srv/ai/doclib/
mkdir -p /srv/ai/apps
for page in start authorise; do
  [ -d "/srv/ai/apps/$page" ] || [ ! -d "/srv/ai/apps/$page.old" ] || mv "/srv/ai/apps/$page.old" "/srv/ai/apps/$page"
  rm -rf "/srv/ai/apps/$page.new"
  cp -r "deploy/apps/$page" "/srv/ai/apps/$page.new"
  chmod -R u=rwX,go=rX "/srv/ai/apps/$page.new"
  rm -rf "/srv/ai/apps/$page.old"
  [ ! -d "/srv/ai/apps/$page" ] || mv "/srv/ai/apps/$page" "/srv/ai/apps/$page.old"
  mv "/srv/ai/apps/$page.new" "/srv/ai/apps/$page" || { [ ! -d "/srv/ai/apps/$page.old" ] || mv "/srv/ai/apps/$page.old" "/srv/ai/apps/$page"; exit 1; }
done
private_group=$(stat -c %G /srv/ai/secrets)
if [ "$private_group" = root ]; then
  private_folder_mode=700
  private_file_mode=600
else
  private_folder_mode=750
  private_file_mode=640
fi
artybox=/srv/ai/apps/artybox
if [ -d deploy/artybox-site ]; then
  install -d -m 755 "$artybox"
  rm -rf "$artybox/site.new" "$artybox/site.old"
  cp -r deploy/artybox-site "$artybox/site.new"
  chmod -R u=rwX,go=rX "$artybox/site.new"
  [ ! -d "$artybox/site" ] || mv "$artybox/site" "$artybox/site.old"
  mv "$artybox/site.new" "$artybox/site" || { [ ! -d "$artybox/site.old" ] || mv "$artybox/site.old" "$artybox/site"; exit 1; }
fi
if [ -f deploy/artybox-character.vrm ]; then
  install -d -m "$private_folder_mode" -o root -g "$private_group" /srv/ai/artybox
  install -m "$private_file_mode" -o root -g "$private_group" deploy/artybox-character.vrm /srv/ai/artybox/character.vrm
  install -d -m 755 /etc/systemd/system/brain.service.d
  printf "[Service]\nEnvironment=ARTYBOX_VRM_FILE=/srv/ai/artybox/character.vrm\n" > /etc/systemd/system/brain.service.d/artybox.conf
fi
if [ -d deploy/artybox-characters ]; then
  install -d -m "$private_folder_mode" -o root -g "$private_group" /srv/ai/artybox
  [ -d /srv/ai/artybox/characters ] || [ ! -d /srv/ai/artybox/characters.old ] || mv /srv/ai/artybox/characters.old /srv/ai/artybox/characters
  rm -rf /srv/ai/artybox/characters.new /srv/ai/artybox/characters.old
  install -d -m "$private_folder_mode" -o root -g "$private_group" /srv/ai/artybox/characters.new
  find deploy/artybox-characters -mindepth 1 -maxdepth 1 -type f -regextype posix-extended -iregex ".*[.](vrm|vrma|glb)" -exec install -m "$private_file_mode" -o root -g "$private_group" -t /srv/ai/artybox/characters.new {} +
  [ ! -f deploy/artybox-characters/artybox-addons.json ] || install -m "$private_file_mode" -o root -g "$private_group" deploy/artybox-characters/artybox-addons.json /srv/ai/artybox/characters.new/
  [ ! -d /srv/ai/artybox/characters ] || mv /srv/ai/artybox/characters /srv/ai/artybox/characters.old
  mv /srv/ai/artybox/characters.new /srv/ai/artybox/characters || { [ ! -d /srv/ai/artybox/characters.old ] || mv /srv/ai/artybox/characters.old /srv/ai/artybox/characters; exit 1; }
  rm -rf /srv/ai/artybox/characters.old
  install -d -m 755 /etc/systemd/system/brain.service.d
  printf "[Service]\nEnvironment=ARTYBOX_VRM_DIR=/srv/ai/artybox/characters\n" > /etc/systemd/system/brain.service.d/artybox-characters.conf
fi
rm -rf deploy
systemctl daemon-reload
if systemctl is-enabled --quiet mcpo 2>/dev/null; then systemctl disable --now mcpo; fi
systemctl enable tool-hub
systemctl enable docs-library docs-library-refresh.timer
systemctl start docs-library-refresh.timer
if [ -f /etc/arty-backup.key ]; then systemctl enable arty-backup.timer; systemctl start arty-backup.timer; else echo "nightly backups are off: make /etc/arty-backup.key (docs/setup.md, Backups) and deploy again"; fi
systemctl try-restart arty-key-proxy
systemctl restart tool-hub brain docs-library
sleep 10
systemctl is-active tool-hub brain docs-library
brain_port=$(sed -n "s/^BRAIN_PORT=//p" /srv/ai/secrets/brain.env | tail -n 1)
new_brain_answers() { python3 -I -c "import sys, urllib.request; sys.exit(b\"<title>Arty is running</title>\" not in urllib.request.urlopen(sys.argv[1], timeout=5).read())" "http://127.0.0.1:${brain_port:-8081}/start" 2>/dev/null; }
whole_start() { for unit in tool-hub brain docs-library; do systemctl is-active --quiet "$unit" || return 1; done; new_brain_answers; }
for try in $(seq 30); do if whole_start; then break; fi; sleep 2; done
if whole_start; then
  rm -rf /srv/ai/apps/ios /srv/ai/apps/ios.new /srv/ai/apps/ios.old /srv/ai/apps/start.old /srv/ai/apps/authorise.old /srv/ai/apps/artybox/site.old
else
  echo "the old web page was left in place in /srv/ai/apps/ios: not every part runs, or the new brain does not answer. Look at systemctl status tool-hub brain docs-library, then deploy again" >&2
  exit 1
fi
[ ! -d /srv/ai/apps/beta/ios ] || echo "the old copy at /srv/ai/apps/beta/ios was left in place: delete it once the start page is checked"'
REMOTE
ssh "$DESKTOP" '[ -d ~/.local/browser-agent ] || { mkdir -p ~/.local && mkdir -m 700 ~/.local/browser-agent; }'
scp -q arty-pc/page_sight.py "$DESKTOP:.local/browser-agent/page_sight.py"
scp -q arty-pc/page_target.py "$DESKTOP:.local/browser-agent/page_target.py"
scp -q arty-pc/click_rules.py "$DESKTOP:.local/browser-agent/click_rules.py"
scp -q arty-pc/browser_agent.py "$DESKTOP:.local/browser-agent/browser_agent.py"
scp -q arty-pc/web_host.py "$DESKTOP:.local/browser-agent/web_host.py"
scp -q arty-pc/site_check.py "$DESKTOP:.local/browser-agent/site_check.py"
scp -q arty-pc/site_measures.py "$DESKTOP:.local/browser-agent/site_measures.py"
scp -q arty-pc/site_gate.py "$DESKTOP:.local/browser-agent/site_gate.py"
scp -q arty-pc/site_window.py "$DESKTOP:.local/browser-agent/site_window.py"
scp -q hub/public_proxy.py "$DESKTOP:.local/browser-agent/public_proxy.py"
doc2text_upload=$(ssh "$DESKTOP" mktemp)
scp -q arty-pc/doc2text "$DESKTOP:$doc2text_upload"
scp -q arty-pc/run.sh "$DESKTOP:.local/browser-agent/run.sh"
scp -q arty-pc/setup-browser arty-pc/requirements-browser.txt arty-pc/arty-browser.service "$DESKTOP:.local/browser-agent/"
launcher_upload=$(ssh "$DESKTOP" mktemp -d)
[[ $launcher_upload =~ ^/tmp/tmp\.[A-Za-z0-9]+$ ]] || { echo "unexpected temporary folder on the desktop: $launcher_upload" >&2; exit 1; }
scp -q arty-pc/sign-in-browser arty-pc/sign-in-google arty-pc/sign-in-apps "$DESKTOP:$launcher_upload/"
scp -q arty-pc/sign-in-browser.desktop arty-pc/sign-in-google.desktop arty-pc/sign-in-apps.desktop "$DESKTOP:$launcher_upload/"
launcher_sums=$(cd arty-pc && sha256sum sign-in-browser sign-in-google sign-in-apps sign-in-browser.desktop sign-in-google.desktop \
  sign-in-apps.desktop | base64 -w0)
doc2text_sum=$(sha256sum < arty-pc/doc2text | cut -d" " -f1)
scp -q arty-pc/arty-style "$DESKTOP:.local/bin/arty-style"
# Arty's own desktop look (arty-style) uses these dark themes; installs only if missing.
ssh "$DESKTOP" 'dpkg -s arc-theme papirus-icon-theme >/dev/null 2>&1 || sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q arc-theme papirus-icon-theme >/dev/null'
ssh "$DESKTOP" "pinned='$YT_DLP_VERSION' sh -s" < arty-pc/install-yt-dlp
ssh "$DESKTOP" 'dpkg -s python3-openpyxl >/dev/null 2>&1 || sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-openpyxl >/dev/null'
ssh "$DESKTOP" 'mkdir -p ~/.local/browser-agent/gmail-extension'
scp -q extensions/gmail/background.js extensions/gmail/update-notice.js extensions/gmail/options.html extensions/gmail/options.js \
  extensions/gmail/icon128.png extensions/gmail/manifest.json extensions/gmail/README.md "$DESKTOP:.local/browser-agent/gmail-extension/"
printf '{"site": "%s"}\n' "$arty_site_origin" | ssh "$DESKTOP" 'cat > ~/.local/browser-agent/gmail-extension/update-source.json'
printf '%s' "$own_apps" \
  | ssh "$DESKTOP" 'sudo install -d -o root -g root -m 755 /etc/arty && sudo tee /etc/arty/own-apps.json.new >/dev/null && sudo chown root:root /etc/arty/own-apps.json.new && sudo chmod 644 /etc/arty/own-apps.json.new && sudo mv /etc/arty/own-apps.json.new /etc/arty/own-apps.json && rm -f ~/.local/browser-agent/own-apps.json'
ssh "$DESKTOP" "upload='$launcher_upload' sums='$launcher_sums'"' sh -s' <<'LAUNCHERS'
set -e
sudo install -d -o root -g root -m 755 /usr/local/share/applications
for launcher in sign-in-browser sign-in-google sign-in-apps; do
  sudo install -o root -g root -m 755 "$upload/$launcher" /usr/local/bin/$launcher
  sudo install -o root -g root -m 644 "$upload/$launcher.desktop" /usr/local/share/applications/$launcher.desktop
  rm -f ~/.local/bin/$launcher ~/.local/share/applications/$launcher.desktop
done
rm -rf "$upload"
installed_sums=$(cd /usr/local/bin && sha256sum sign-in-browser sign-in-google sign-in-apps
  cd /usr/local/share/applications && sha256sum sign-in-browser.desktop sign-in-google.desktop sign-in-apps.desktop)
if [ "$installed_sums" != "$(printf '%s' "$sums" | base64 -d)" ]; then
  for launcher in sign-in-browser sign-in-google sign-in-apps; do
    sudo rm -f /usr/local/bin/$launcher /usr/local/share/applications/$launcher.desktop
  done
  echo "the sign-in launchers changed on the desktop between upload and install, so they were removed" >&2
  exit 1
fi
LAUNCHERS
ssh "$DESKTOP" 'chmod +x ~/.local/browser-agent/run.sh ~/.local/bin/arty-style; mkdir -p ~/Desktop
  for launcher in sign-in-browser sign-in-google sign-in-apps; do
    rm -f ~/Desktop/$launcher.desktop
    sudo install -o root -g root -m 755 /usr/local/share/applications/$launcher.desktop ~/Desktop/$launcher.desktop
    # XFCE only runs desktop launchers whose checksum is recorded as trusted.
    DISPLAY=:0 gio set ~/Desktop/$launcher.desktop metadata::xfce-exe-checksum "$(sha256sum ~/Desktop/$launcher.desktop | cut -d" " -f1)" 2>/dev/null || true
  done'

ssh "$DESKTOP" "sudo install -o root -g root -m 755 '$doc2text_upload' /usr/local/bin/doc2text && rm -f '$doc2text_upload' && { [ \"\$(sha256sum < /usr/local/bin/doc2text | cut -d' ' -f1)\" = '$doc2text_sum' ] || { sudo rm -f /usr/local/bin/doc2text; echo 'doc2text changed on the desktop between upload and install, so it was removed' >&2; exit 1; }; }"
ssh "$DESKTOP" 'sh ~/.local/browser-agent/setup-browser' \
  || echo "WARNING: Arty's browser is not set up on the desktop: sort out what it says above and deploy again; the rest goes on" >&2
keep_an_own_file() {
  ssh "$PROXMOX" bash -s -- "$@" <<'KEEP'
set -euo pipefail
live_file=$1 new_sum=$2 put_there=$3
if [ -L "$put_there" ]; then
  rm "$put_there"
  echo "$put_there was a link, so the link was removed and a new list begins"
fi
if [ -e "$live_file" ] || [ -L "$live_file" ]; then
  live_sum=$(sha256sum "$live_file" 2>/dev/null | cut -d' ' -f1) || live_sum=unreadable
  if ! grep -qsxF "$live_sum" "$put_there"; then
    number=1
    while [ -e "$live_file.own-$number" ] || [ -L "$live_file.own-$number" ]; do number=$((number + 1)); done
    mv -T "$live_file" "$live_file.own-$number"
    echo "$live_file was not put there by a deploy, so it is kept as $live_file.own-$number and Arty's takes its place"
  fi
fi
grep -qsxF "$new_sum" "$put_there" || echo "$new_sum" >> "$put_there"
KEEP
}
for bot in "discord/arty_discord.py:$ARTY_DISCORD_ID" "telegram/arty_telegram.py:$ARTY_TELEGRAM_ID" "whatsapp/arty_whatsapp.py:$ARTY_WHATSAPP_ID"; do
  source_file=chat-bots/${bot%%:*}
  server_id=${bot##*:}
  if [ -z "$server_id" ]; then
    echo "$(basename "$source_file") skipped: no PufferPanel server id set"
    continue
  fi
  bot_files=(chat-bots/shared/arty_bot.py)
  bot_folder=$(dirname "$source_file")
  for part in "$bot_folder"/whatsapp_*.py "$bot_folder"/linked_route.py "$bot_folder"/linked_helper/{*.go,go.mod,go.sum}; do
    [ ! -f "$part" ] || [[ $part == *_test.go ]] || bot_files+=("$part")
  done
  bot_files+=("$source_file")
  restart_mark="$PUFFER_DIR/.arty-restart-$server_id"
  is_restart_due=$(ssh "$PROXMOX" "[ ! -e '$restart_mark' ] || echo yes")
  changed_files=0
  for bot_file in "${bot_files[@]}"; do
    live_folder="$PUFFER_DIR/$server_id"
    [[ $bot_file != */linked_helper/* ]] || live_folder+=/linked_helper
    live_file="$live_folder/$(basename "$bot_file")"
    local_sum=$(sha256sum "$bot_file" | cut -d' ' -f1)
    live_sum=$(ssh "$PROXMOX" "sha256sum '$live_file' 2>/dev/null | cut -d' ' -f1")
    [ "$local_sum" != "$live_sum" ] || [ "$is_restart_due" = yes ] || continue
    [ "$changed_files" != 0 ] || ssh "$PROXMOX" "touch '$restart_mark'"
    [[ $bot_file != */linked_helper/* ]] || ssh "$PROXMOX" "install -d -o $PUFFER_UID -g $PUFFER_UID '$live_folder'"
    case "$bot_file" in
      */linked_*|*/whatsapp_helper.py|*/whatsapp_linking.py) keep_an_own_file "$live_file" "$local_sum" "$PUFFER_DIR/$server_id/.arty-files.sha256" ;;
    esac
    scp -q "$bot_file" "$PROXMOX:$live_file"
    ssh "$PROXMOX" "chown $PUFFER_UID:$PUFFER_UID '$live_file'"
    changed_files=$((changed_files + 1))
  done
  if [ "$changed_files" = 0 ]; then
    echo "$(basename "$source_file") unchanged, left running"
    continue
  fi
  running_bot=$(ssh "$PROXMOX" "pct exec $PUFFER_CT -- docker ps -q -f name=^$server_id\$ || true")
  if [ -n "$running_bot" ]; then
    ssh "$PROXMOX" "pct exec $PUFFER_CT -- docker restart -t 10 $server_id >/dev/null && rm -f '$restart_mark'"
  else
    echo "$(basename "$source_file") updated, but its bot isn't running: start it in PufferPanel"
  fi
done
stop_without_the_deploy_lock "the last line"
echo deployed
