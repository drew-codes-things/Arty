#!/bin/bash
# One-off (and safe to re-run) setup for Arty's extra capabilities. Run from the laptop.
set -euo pipefail
cd "$(dirname "$0")"
HOSTS_FILE=${ARTY_HOSTS_FILE:-./hosts.env}
if [ -f "$HOSTS_FILE" ]; then
  . "$HOSTS_FILE"
fi
PROXMOX=${PROXMOX:-proxmox}
CT=${CT:-104}
DESKTOP_VMID=${DESKTOP_VMID:-105}
AI_ADDRESS=${AI_ADDRESS:?set AI_ADDRESS, see hosts.env.example}
DESKTOP_ADDRESS=${DESKTOP_ADDRESS:?set DESKTOP_ADDRESS, see hosts.env.example}
HOST_ADDRESS=${HOST_ADDRESS:?set HOST_ADDRESS, see hosts.env.example}
NETWORK=${NETWORK:?set NETWORK, see hosts.env.example}
DESKTOP=${DESKTOP:-ai@$DESKTOP_ADDRESS}
HEAL_GUESTS=${HEAL_GUESTS:-}
NEXTCLOUD_CT=${NEXTCLOUD_CT:-}
HOST_FACTS_FILE=${HOST_FACTS_FILE:-}
TIMEZONE=${TIMEZONE:-Europe/London}
SET_BACKUP_JOBS=${SET_BACKUP_JOBS:-yes}
BACKUP_JOB=${BACKUP_JOB:-}
YT_DLP_VERSION=${YT_DLP_VERSION:-}
case "$YT_DLP_VERSION" in
  *[!0-9.]*) echo "YT_DLP_VERSION may only hold digits and dots" >&2; exit 1 ;;
esac
case "$HOST_FACTS_FILE" in
  "" | /*) ;;
  *) echo "HOST_FACTS_FILE must be an absolute path" >&2; exit 1 ;;
esac
case "$HOST_FACTS_FILE" in
  *[!A-Za-z0-9/._-]*) echo "HOST_FACTS_FILE may only hold letters, digits and / . _ -" >&2; exit 1 ;;
esac
case "$BACKUP_JOB" in
  *[!A-Za-z0-9_-]*) echo "BACKUP_JOB may only hold letters, digits, _ and -" >&2; exit 1 ;;
esac

echo "== desktop VM: document, OCR and clipboard tools"
ssh "$DESKTOP" 'sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq poppler-utils pandoc tesseract-ocr tesseract-ocr-eng xlsx2csv python3-openpyxl xclip wmctrl file ffmpeg >/dev/null && mkdir -p ~/library ~/repos ~/Downloads ~/.local/bin'
ssh "$DESKTOP" "pinned='$YT_DLP_VERSION' sh -s" < arty-pc/install-yt-dlp
echo "   installed"

scp -q bin/homelab-facts "$PROXMOX:/usr/local/sbin/homelab-facts"
scp -q bin/homelab-security "$PROXMOX:/usr/local/sbin/homelab-security"
scp -q bin/arty-gpu-select "$PROXMOX:/usr/local/sbin/arty-gpu-select"
scp -q services/arty-gpu-select.service "$PROXMOX:/etc/systemd/system/arty-gpu-select.service"
ssh "$PROXMOX" bash -s -- "$CT" "$DESKTOP_VMID" "$AI_ADDRESS" "$DESKTOP_ADDRESS" "$HOST_ADDRESS" "$NETWORK" \
  "$HEAL_GUESTS" "$NEXTCLOUD_CT" "$TIMEZONE" "$SET_BACKUP_JOBS" "$HOST_FACTS_FILE" "$BACKUP_JOB" <<'REMOTE'
set -euo pipefail
CT=$1
DESKTOP_VMID=$2
AI_ADDRESS=$3
DESKTOP_ADDRESS=$4
HOST_ADDRESS=$5
NETWORK=$6
HEAL_GUESTS=$7
NEXTCLOUD_CT=$8
TIMEZONE=$9
SET_BACKUP_JOBS=${10}
HOST_FACTS_FILE=${11}
BACKUP_JOB=${12}

set_secret() {
  pct exec $CT -- bash -c 'f=/srv/ai/secrets/$1; k=$2; v=$(cat); umask 077; touch "$f"; grep -v "^$k=" "$f" > "$f.tmp" || true; printf "%s=%s\n" "$k" "$v" >> "$f.tmp"; m=600; [ -z "$(find /srv/ai/secrets -maxdepth 0 -perm -g=rx)" ] || m=640; chmod $m "$f.tmp"; mv "$f.tmp" "$f"' _ "$1" "$2"
}
has_secret() {
  pct exec $CT -- grep -q "^$2=" "/srv/ai/secrets/$1" 2>/dev/null
}

echo "== Proxmox: ai@pve can read status everywhere and snapshot VM $DESKTOP_VMID only"
pveum role add ArtyDesktop -privs "VM.Audit VM.Snapshot" 2>/dev/null || pveum role modify ArtyDesktop -privs "VM.Audit VM.Snapshot"
pveum user add ai@pve --comment "Arty AI: read-only, plus snapshots of its own desktop" 2>/dev/null || true
pveum role add ArtyHeal -privs "VM.Audit VM.PowerMgmt" 2>/dev/null || pveum role modify ArtyHeal -privs "VM.Audit VM.PowerMgmt"  # Audit too: a role on a guest replaces the one inherited from /
for vmid in $HEAL_GUESTS; do
  pveum acl modify /vms/$vmid -user ai@pve -role ArtyHeal
  pveum acl modify /vms/$vmid -token 'ai@pve!arty' -role ArtyHeal
done
pveum acl modify / -user ai@pve -role PVEAuditor
pveum acl modify /vms/$DESKTOP_VMID -user ai@pve -role ArtyDesktop
if ! has_secret homelab.env PVE_TOKEN; then
  pveum user token remove ai@pve arty 2>/dev/null || true
  pveum user token add ai@pve arty --privsep 0 --comment "Arty homelab tools" --output-format json \
    | python3 -c 'import json,sys; print("ai@pve!arty=" + json.load(sys.stdin)["value"], end="")' \
    | set_secret homelab.env PVE_TOKEN
fi
pct push $CT /etc/pve/pve-root-ca.pem /srv/ai/secrets/pve-root-ca.pem --perms 644
echo "   done"

echo "== Nextcloud: separate 'arty' account (share folders with it from your own account)"
nc() { pct exec "$NEXTCLOUD_CT" -- docker exec -u www-data "$@"; }
if [ -z "$NEXTCLOUD_CT" ]; then
  echo "   skipped (NEXTCLOUD_CT is empty)"
elif ! nc nextcloud php occ user:info arty >/dev/null 2>&1; then
  # The login password is never needed again (Arty uses an app password), so it is random and discarded.
  openssl rand -base64 33 | pct exec "$NEXTCLOUD_CT" -- bash -c 'read -r pass; docker exec -u www-data -e OC_PASS="$pass" nextcloud php occ user:add --password-from-env --display-name Arty arty >/dev/null'
fi
if [ -n "$NEXTCLOUD_CT" ] && ! has_secret homelab.env NEXTCLOUD_APP_PASSWORD; then
  token=$(nc nextcloud php occ user:auth-tokens:add --name "Arty AI server" arty 2>/dev/null | grep -E '^[A-Za-z0-9-]{20,}$' | tail -1)
  if [ -n "$token" ]; then
    printf '%s' "$token" | set_secret homelab.env NEXTCLOUD_APP_PASSWORD
    printf 'arty' | set_secret homelab.env NEXTCLOUD_USER
  else
    echo "   WARNING: could not create the Nextcloud app password; Nextcloud tools stay off"
  fi
fi
echo "   done"

echo "== CT $CT: 6 GB RAM, time zone $TIMEZONE"
pct set $CT -memory 6144
pct exec $CT -- timedatectl set-timezone "$TIMEZONE"

echo "== CT $CT: SearXNG (private web search)"
pct exec $CT -- bash -s <<'INNER'
set -euo pipefail
mkdir -p /srv/ai/searxng
if [ ! -f /srv/ai/searxng/settings.yml ]; then
  bridge=$(ip -4 -o addr show dev docker0 2>/dev/null | awk '{print $4}' | cut -d/ -f1 | head -n 1) || bridge=
  if [ -z "$bridge" ]; then
    echo "docker0 has no IPv4 address yet, so the local docs search can't be pointed at it: start Docker on this container and run provision.sh again" >&2
    exit 1
  fi
  umask 077
  cat > /srv/ai/searxng/settings.yml <<EOF
use_default_settings: true
general:
  instance_name: "Arty search"
server:
  secret_key: "$(openssl rand -hex 32)"
  limiter: false
  image_proxy: false
search:
  safe_search: 0
  formats: [html, json]
engines:
  - name: bing
    disabled: false
  - name: mojeek
    disabled: false
  - name: startpage
    disabled: false
  - name: local docs
    engine: json_engine
    shortcut: ldocs
    categories: [general, it]
    paging: false
    enable_http: true
    search_url: http://$bridge:8889/search?q={query}&gate=coding&limit=5
    results_query: results
    url_query: url
    title_query: title
    content_query: snippet
    timeout: 2.0
    disabled: false
EOF
  chmod 644 /srv/ai/searxng/settings.yml
fi
if ! docker inspect searxng >/dev/null 2>&1; then
  docker run -d --name searxng --restart unless-stopped -p 127.0.0.1:8888:8080 \
    -v /srv/ai/searxng:/etc/searxng -e SEARXNG_BASE_URL=http://127.0.0.1:8888/ searxng/searxng:latest >/dev/null
fi
echo "   searxng is up"
INNER

echo "== CT $CT: the embedding model for the document library (through ArtyEngine)"
pct exec $CT -- env EMBEDDING_PULL_SECONDS="${EMBEDDING_PULL_SECONDS:-1800}" EMBEDDING_SOURCE="${EMBEDDING_SOURCE:-}" bash -s <<'INNER' || echo "   WARNING: the embedding model step failed; the rest goes on. Later, on CT $CT: ai-pull nomic-embed-text"
set -uo pipefail
engine_settings=${ARTY_ENGINE_ENV:-/srv/ai/secrets/engine.env}
engine_setting() {
  [ ! -r "$engine_settings" ] || sed -n "s/^$1=//p" "$engine_settings" | tail -n 1
}
engine=${ARTY_ENGINE_URL:-$(engine_setting ARTY_ENGINE_URL)}
engine=${engine:-http://127.0.0.1:11438}
engine_key=$(engine_setting ARTY_ENGINE_KEY)
ask_engine() {
  { [ -z "$engine_key" ] || printf 'Authorization: Bearer %s\n' "$engine_key"; } | curl -H @- "$@"
}
model=nomic-embed-text
pull_seconds=${EMBEDDING_PULL_SECONDS:-1800}
source=${EMBEDDING_SOURCE:-}
later="once that is sorted, run on this container: ai-pull $model"
if ! ask_engine -fsS --max-time 5 "$engine/api/version" >/dev/null; then
  echo "   skipped: ArtyEngine isn't answering at $engine (install it first, README step 1); $later"
  exit 0
fi
if ! listed=$(ask_engine -fsS --max-time 30 "$engine/api/tags"); then
  echo "   skipped: the engine couldn't list its models; $later"
  exit 0
fi
if printf '%s' "$listed" | jq -e --arg model "$model" '.models[]? | select(.name == $model or .name == ($model + ":latest"))' >/dev/null; then
  echo "   $model is already installed"
  exit 0
fi
if ! reply=$(ask_engine -sS --max-time "$pull_seconds" -w '\n%{http_code}' -H 'Content-Type: application/json' \
    -d "$(jq -cn --arg model "$model" --arg source "$source" '{model: $model} + (if $source == "" then {} else {source: $source} end) + {stream: false}')" "$engine/api/pull"); then
  echo "   skipped: the download didn't finish within $pull_seconds s or the engine stopped answering; the engine may still be downloading it, so wait for it to finish (ai-models lists it), or if it never appears, $later"
  exit 0
fi
status=$(printf '%s\n' "$reply" | tail -n 1)
if [ "$status" != 200 ]; then
  reason=$(printf '%s\n' "$reply" | sed '$d' | jq -r '.error // empty' 2>/dev/null)
  echo "   skipped: the engine couldn't download $model (HTTP $status: ${reason:-no reason given}); $later"
  if [ -z "$source" ]; then
    echo "   to download it from a GGUF build you pick, run provisioning again with EMBEDDING_SOURCE=hf.co/<owner>/<repo>:<quant>, or run on this container: ai-pull $model --from hf.co/<owner>/<repo>:<quant>"
  fi
  exit 0
fi
echo "   $model is installed"
INNER

echo "== CT $CT: HTTPS for starfire.ai (browsers only allow the microphone on https)"
pct exec $CT -- bash -s -- "$AI_ADDRESS" <<'INNER'
set -euo pipefail
AI_ADDRESS=$1
command -v caddy >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -qq caddy >/dev/null
cat > /etc/caddy/Caddyfile <<EOF
# starfire.ai (Arty's chat dashboard, on :8090) over HTTPS on the home network, with Caddy's own local CA.
# Trust it on a device by importing /srv/ai/secrets/arty-https-ca.crt (or click through the warning once).
{
	default_sni $AI_ADDRESS
}

https://$AI_ADDRESS:8443, https://$AI_ADDRESS:8444 {
	tls internal
	# Files Arty converts for you: the brain serves them to anyone holding the link's token.
	reverse_proxy /arty-files/* 127.0.0.1:8081
	reverse_proxy 127.0.0.1:8090
}
EOF
systemctl enable --now caddy >/dev/null 2>&1
systemctl reload caddy
for _ in $(seq 1 20); do [ -f /var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt ] && break; sleep 1; done
install -m 644 /var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt /srv/ai/secrets/arty-https-ca.crt
echo "   https://$AI_ADDRESS:8443 is up"
INNER

echo "== Proxmox: daily host facts (updates waiting, last backups) for Arty's weekly report"
if [ -z "$HOST_FACTS_FILE" ]; then
  echo "   skipped (HOST_FACTS_FILE is empty)"
else
chmod 755 /usr/local/sbin/homelab-facts  # copied over before this block
cat > /etc/systemd/system/homelab-facts.service <<EOF
[Unit]
Description=Write host facts (updates, backups) for Arty's weekly report

[Service]
Type=oneshot
Environment=HOST_FACTS_FILE=$HOST_FACTS_FILE
ExecStart=/usr/local/sbin/homelab-facts
EOF
cat > /etc/systemd/system/homelab-facts.timer <<'EOF'
[Unit]
Description=Daily host facts for Arty

[Timer]
OnCalendar=*-*-* 07:00
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now homelab-facts.timer >/dev/null
HOST_FACTS_FILE=$HOST_FACTS_FILE /usr/local/sbin/homelab-facts
fi

echo "== Arty API key and alert token"
if ! has_secret brain.env ARTY_API_KEY; then
  printf 'sk-arty-%s' "$(openssl rand -hex 24)" | set_secret brain.env ARTY_API_KEY
fi
# Uptime Kuma's webhook to /hooks/alert carries this token in its URL.
if ! has_secret brain.env ALERT_TOKEN; then
  openssl rand -hex 24 | tr -d "\n" | set_secret brain.env ALERT_TOKEN
fi
pct exec $CT -- bash -c 'umask 077; . /srv/ai/secrets/brain.env
cat > /srv/ai/secrets/arty-api.txt <<EOF
Arty API (home network only). Docs: docs/API.md in the Arty project.
base_url: http://$1:8081/v1
api_key: $ARTY_API_KEY
model: Arty   (or arty/<model> to pick a model per request)

Notifications: Updates in the Arty phone and desktop apps.
EOF' _ "$AI_ADDRESS"
echo "   saved in /srv/ai/secrets/arty-api.txt on CT $CT"

echo "== Proxmox: security watch (new SSH logins, failed-login bursts, new devices, new open ports)"
chmod 755 /usr/local/sbin/homelab-security  # copied over before this block
mkdir -p /etc/homelab
token=$(pct exec $CT -- sed -n 's/^ALERT_TOKEN=//p' /srv/ai/secrets/brain.env)
( umask 077; printf 'BRAIN_URL=http://%s:8081\nALERT_TOKEN=%s\nNETWORK=%s\nHOST_ADDRESS=%s\nEXTRA_SERVERS=%s\n' "$AI_ADDRESS" "$token" "$NETWORK" "$HOST_ADDRESS" "$DESKTOP_ADDRESS" > /etc/homelab/arty.env )
cat > /etc/systemd/system/homelab-security.service <<'EOF'
[Unit]
Description=Homelab security watch (alerts through Arty)

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/homelab-security
EOF
cat > /etc/systemd/system/homelab-security.timer <<'EOF'
[Unit]
Description=Homelab security watch every 10 minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec=10min

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now homelab-security.timer >/dev/null

echo "== GPU: CT $CT gets the NVIDIA or AMD card that is fitted (AMD is untested), checked at every boot"
ROCM_LIBRARIES_VERSION=10.0.0
ROCM_BUILD_TARGETS="gfx908 gfx90a gfx942 gfx950 gfx1010 gfx1011 gfx1012 gfx1030 gfx1031 gfx1032 gfx1033 gfx1034 gfx1035 gfx1036 gfx1100 gfx1101 gfx1102 gfx1103 gfx1150 gfx1151 gfx1152 gfx1200 gfx1201"
chmod 755 /usr/local/sbin/arty-gpu-select  # copied over before this block
systemctl daemon-reload
systemctl enable arty-gpu-select.service >/dev/null 2>&1
/usr/local/sbin/arty-gpu-select --dry-run
gpu_kind=$(/usr/local/sbin/arty-gpu-select --kind)
case "$gpu_kind" in
  amd-rocm | amd-vulkan)
    echo "   AMD card: the Vulkan loader and Mesa's Vulkan driver in CT $CT for ArtyEngine's Vulkan runtime build (the fallback for ROCm)"
    pct exec $CT -- bash -c 'DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libvulkan1 mesa-vulkan-drivers >/dev/null' \
      || echo "   WARNING: the Vulkan packages did not install; the rest goes on"
    ;;
esac
if [ "$gpu_kind" = amd-rocm ]; then
  gfx_target=$(/usr/local/sbin/arty-gpu-select --gfx-target)
  if [ -z "$gfx_target" ]; then
    echo "   WARNING: the card's gfx target can't be read from /sys/class/kfd, so no ROCm kernel package is guessed; ArtyEngine's README, AMD GPUs (untested), covers the install by hand"
  elif ! echo " $ROCM_BUILD_TARGETS " | grep -q " $gfx_target "; then
    echo "   AMD card target $gfx_target: ArtyEngine's ROCm build carries no code for it and AMD has no ROCm $ROCM_LIBRARIES_VERSION kernel package for it, so nothing ROCm is installed: Vulkan only (ArtyEngine's Vulkan build)"
  else
    echo "   AMD card with /dev/kfd ($gfx_target): ROCm $ROCM_LIBRARIES_VERSION libraries and the $gfx_target kernels in CT $CT for ArtyEngine's ROCm runtime build"
    echo "   untested: the kernel package is checked by a folder named rocm_sdk_device_$gfx_target, a name no real AMD package has been seen to use yet; if the check fails after pip installed it, list the folder's site-packages and set the name from what is there"
    pct exec $CT -- bash -s -- "$ROCM_LIBRARIES_VERSION" "$gfx_target" <<'INNER' || echo "   WARNING: the ROCm libraries step failed; the rest goes on. ArtyEngine's README, AMD GPUs (untested), covers it by hand"
set -euo pipefail
folder=/srv/ai/arty-engine/rocm-$(echo "$1" | cut -d. -f1,2)
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv >/dev/null
[ -x "$folder/bin/pip" ] || python3 -m venv "$folder"
"$folder/bin/pip" install -q --no-cache-dir --index-url https://stable.repo.amd.com/rocm/whl-next/ "rocm[libraries,device-$2]==$1"
[ -n "$(find "$folder" -maxdepth 5 -type d \( -name "rocm_sdk_device_$2" -o -name "rocm_sdk_device_$2[-.]*" \) | head -1)" ] || { echo "   no ROCm kernel package for $2 was installed in $folder; pip only warns when AMD does not offer one. The folder name this looks for (rocm_sdk_device_$2) is untested on a real card, so list $folder's site-packages before taking this as final" >&2; exit 1; }
folders=$(find "$folder" \( -name 'libamdhip64.so.7*' -o -name 'libhipblas.so.3*' -o -name 'librocblas.so.5*' \) -exec dirname {} \; | sort -u)
[ "$(echo "$folders" | grep -c .)" -ge 2 ] || { echo "   the ROCm libraries are not all in $folder after the install" >&2; exit 1; }
echo "   ROCm libraries in these folders; list both in runtimes.rocm.library_path of ArtyEngine's engine.json:"
echo "$folders" | sed 's/^/     /'
INNER
  fi
fi

echo "== CT $CT: a main model that fits this machine (a suggestion only, nothing is downloaded)"
pct exec $CT -- bash -s <<'INNER' || echo "   WARNING: no model could be suggested; the rest goes on"
set -uo pipefail
engine_settings=${ARTY_ENGINE_ENV:-/srv/ai/secrets/engine.env}
engine_setting() {
  [ ! -r "$engine_settings" ] || sed -n "s/^$1=//p" "$engine_settings" | tail -n 1
}
engine=${ARTY_ENGINE_URL:-$(engine_setting ARTY_ENGINE_URL)}
engine=${engine:-http://127.0.0.1:11438}
engine_key=$(engine_setting ARTY_ENGINE_KEY)
sysfs=${SYSFS_ROOT:-/sys}
meminfo=${MEMINFO_FILE:-/proc/meminfo}
ask_for_a_suggestion() {
  { [ -z "$engine_key" ] || printf 'Authorization: Bearer %s\n' "$engine_key"; } \
    | curl -H @- -fsS --max-time 60 -H 'Content-Type: application/json' -d '{}' "$engine/api/suggest" 2>/dev/null
}
card_mb() {
  {
    nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null
    for card in "$sysfs"/class/drm/card*/device/mem_info_vram_total; do
      [ ! -r "$card" ] || echo $(( $(cat "$card") / 1048576 ))
    done
  } | grep -E '^[0-9]+$' | sort -n | tail -n 1
}
say_the_tier() {
  echo "   nothing was downloaded. Every model starts in the careful tier until it passes the check-up: docs/setup.md, Which model"
}
suggestion_in_words() {
  jq -er 'def plain: tostring | gsub("[[:cntrl:]]"; " ");
    if (has("suggested") | not) or (.why | type) != "string" then error("not a suggestion")
    elif .suggested == null then "   ArtyEngine suggests no model: \(.why | plain)"
    elif (.suggested.model | type) != "string" or (.suggested.model | test("[^[:space:]]") | not) then error("no model named")
    else "   ArtyEngine suggests \(.suggested.model | plain) (\(if .suggested.installed then "installed" else "not installed" end))",
         "   why: \(.why | plain)" end' 2>/dev/null
}
if answer=$(ask_for_a_suggestion) && words=$(printf '%s' "$answer" | suggestion_in_words); then
  printf '%s\n' "$words"
  say_the_tier
  exit 0
fi
echo "   ArtyEngine gave no suggestion at $engine (not installed yet, not running, too old, or its answer couldn't be read), so this goes by memory alone"
card=$(card_mb)
memory=$(awk '/^MemTotal:/ {print int($2 / 1024)}' "$meminfo")
if [ "${card:-0}" -ge 23000 ]; then
  echo "   suggested: a 27B to 32B model at 4-bit"
  echo "   why: it needs roughly 20 GB and the card has $card MiB"
elif [ "${card:-0}" -ge 11500 ]; then
  echo "   suggested: bonsai2.5-27b-ptq1"
  echo "   why: the card has $card MiB, and this is the main model Arty runs on a 12 GB card"
elif [ "${card:-0}" -ge 7500 ]; then
  echo "   suggested: a 7B to 8B model at 4-bit"
  echo "   why: its file is about 5 GB by estimate, which leaves room for the chat in the card's $card MiB"
elif [ "${card:-0}" -ge 3500 ]; then
  echo "   suggested: a 3B to 4B model at 4-bit"
  echo "   why: its file is about 2.5 GB by estimate, which leaves room for the chat in the card's $card MiB"
elif [ "${memory:-0}" -ge 5500 ]; then
  echo "   suggested: a 3B to 4B model at 4-bit, on the processor and slow"
  echo "   why: no card with enough memory was found, its file is about 2.5 GB by estimate and this container has $memory MiB of memory"
else
  echo "   suggested: none"
  echo "   why: the card has ${card:-0} MiB and this container ${memory:-0} MiB of memory, too little for a chat model beside the brain"
fi
say_the_tier
INNER

echo "== CT $CT: media tools (ffmpeg, ImageMagick, tesseract, faster-whisper speech-to-text)"
pct exec $CT -- bash -s <<'INNER'
set -euo pipefail
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ffmpeg imagemagick python3-venv tesseract-ocr tesseract-ocr-eng >/dev/null
mkdir -p /srv/ai/media/models /srv/ai/brain/files
[ -x /srv/ai/media/venv/bin/python ] || python3 -m venv /srv/ai/media/venv
/srv/ai/media/venv/bin/pip install -q --upgrade "faster-whisper==1.1.1" requests "av<14"  # this faster-whisper imports requests (newer huggingface_hub dropped it) and uses an option PyAV 14 removed
/srv/ai/media/venv/bin/pip install -q numpy
# Fetch the speech model now, so the first voice note doesn't wait for a 500 MB download.
/srv/ai/media/venv/bin/python -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8', download_root='/srv/ai/media/models')"
echo "   ffmpeg $(ffmpeg -version | head -1 | cut -d' ' -f3), $("$(command -v magick || command -v convert)" -version | head -1 | cut -d' ' -f2-3), whisper small ready"
INNER

echo "== backups: add the brain and Arty's PC to the vzdump job named in BACKUP_JOB"
if [ "$SET_BACKUP_JOBS" != yes ]; then
  echo "   skipped (SET_BACKUP_JOBS=$SET_BACKUP_JOBS)"
elif [ -z "$BACKUP_JOB" ]; then
  echo "   skipped (BACKUP_JOB is empty)"
else
JOBS_CFG=/etc/pve/jobs.cfg CT=$CT DESKTOP_VMID=$DESKTOP_VMID BACKUP_JOB=$BACKUP_JOB python3 - <<'PY'
import os
import re
import sys
path = os.environ["JOBS_CFG"]
job = os.environ["BACKUP_JOB"]
wanted = [os.environ["CT"], os.environ["DESKTOP_VMID"]]
if not os.path.exists(path):
    print(f"   no {path}, nothing to change")
    sys.exit(0)
text = open(path).read()
found = re.search(rf"^vzdump: {re.escape(job)}\n((?:\t.*\n?)*)", text, re.M)
if not found:
    sys.exit(f"no vzdump job {job} in {path}: set BACKUP_JOB to one of its jobs, or SET_BACKUP_JOBS=no")
vmid = re.search(r"^\tvmid (.+)$", found.group(1), re.M)
if not vmid:
    print(f"   {job} chooses its guests another way (all guests or a pool), left as it is")
    sys.exit(0)
guests = vmid.group(1).split(",")
missing = [guest for guest in wanted if guest not in guests]
if not missing:
    print(f"   {job} already backs up {', '.join(wanted)}")
    sys.exit(0)
start, end = found.start(1) + vmid.start(), found.start(1) + vmid.end()
open(path, "w").write(text[:start] + "\tvmid " + ",".join(guests + missing) + text[end:])
print(f"   added {', '.join(missing)} to {job}")
PY
if [ -f /etc/pve/jobs.cfg ]; then
  grep -E "^\s(vmid|comment|schedule|prune)" /etc/pve/jobs.cfg | sed 's/^/   /'
fi
fi
REMOTE

echo "== the key the tool servers sign in to Arty's PC with"
new_public_key=$(ssh "$PROXMOX" pct exec "$CT" -- bash -s <<'INNER'
set -euo pipefail
key=/srv/ai/mcp/workspace_key
if [ -e "$key" ] || [ -L "$key" ]; then
  if [ -n "$(head -c 1 "$key" 2>/dev/null | tr '\0' x)" ]; then exit 0; fi
  echo "$key is empty or can't be read, so Arty's PC can't be reached with it. Move it away and run this again" >&2
  exit 1
fi
command -v ssh-keygen >/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -qq openssh-client </dev/null >/dev/null
umask 077
if [ ! -s "$key.new" ] || [ ! -s "$key.new.pub" ]; then
  rm -f "$key.new" "$key.new.pub"
  ssh-keygen -q -t ed25519 -N "" -C arty-workspace -f "$key.new" </dev/null >/dev/null
fi
cat "$key.new.pub"
INNER
)
if [ -z "$new_public_key" ]; then
  echo "   already there, left as it is"
else
  printf '%s\n' "$new_public_key" | ssh "$DESKTOP" 'set -e
umask 077
mkdir -p ~/.ssh
allowed=~/.ssh/authorized_keys
line=$(cat)
if [ -s "$allowed" ] && [ -n "$(tail -c 1 "$allowed")" ]; then echo >> "$allowed"; fi
grep -qxF "$line" "$allowed" 2>/dev/null || printf "%s\n" "$line" >> "$allowed"'
  ssh "$PROXMOX" pct exec "$CT" -- bash -s <<'INNER'
set -euo pipefail
key=/srv/ai/mcp/workspace_key
mv "$key.new.pub" "$key.pub"
mv "$key.new" "$key"
INNER
  echo "   made, and Arty's PC accepts it"
fi
echo "== provisioned. Now run ./deploy.sh"
