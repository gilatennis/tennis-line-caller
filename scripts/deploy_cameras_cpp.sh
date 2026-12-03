#!/bin/bash

# deploy_cameras_cpp.sh — build and deploy cameras_cpp/ to every reachable Pi.
#
# Usage: deploy_cameras_cpp.sh [--skip-install-packages] [--skip-build] [--clean]
#                              [--target=<id>] [--serial] [config.json]
#
# Pis are deployed in parallel (one log per Pi; --serial for one at a time).
# uvgRTP is built once per Pi (cameras_cpp/scripts/build_uvgrtp.sh) so our
# builds only compile our own sources.

set -euo pipefail

SKIP_INSTALL=false
SKIP_BUILD=false
CLEAN_BUILD=false
TARGET_ID=""
SERIAL=false
CONFIG_FILE="system_config.json"

# Local time reference for the Pis' systemd-timesyncd. The processing program
# embeds an SNTP server on the central machine; point every Pi at it so the
# cameras stay mutually synchronized even on an offline (production) router.
# The central IP is derived from the config's central_node.ip so it adapts to
# whichever network (dev .18.x / production .0.x) the config describes.
NTP_PORT="4123"

while [[ $# -gt 0 ]]; do
  case "$1" in
  --skip-install-packages)
    SKIP_INSTALL=true
    shift
    ;;
  --skip-build)
    SKIP_BUILD=true
    shift
    ;;
  --clean)
    CLEAN_BUILD=true
    shift
    ;;
  --serial)
    SERIAL=true
    shift
    ;;
  --target=*)
    TARGET_ID="${1#*=}"
    shift
    ;;
  *)
    CONFIG_FILE="$1"
    shift
    ;;
  esac
done

if ! command -v jq >/dev/null; then
  echo "error: jq not installed. Run: brew install jq"
  exit 1
fi

CAMERAS=$(jq -c '.cameras[]' "$CONFIG_FILE")

CENTRAL_IP=$(jq -r '.central_node.ip // empty' "$CONFIG_FILE")
if [[ -z "$CENTRAL_IP" ]]; then
  echo "error: missing central_node.ip in $CONFIG_FILE"
  exit 1
fi

# Reported by each Pi in its discovery status reply ("ver").
CODE_VERSION="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
if ! git diff --quiet HEAD -- cameras_cpp 2>/dev/null || \
   [[ -n "$(git ls-files --others --exclude-standard cameras_cpp 2>/dev/null)" ]]; then
  CODE_VERSION="${CODE_VERSION}-dirty"
fi

install_packages() {
  ip=$1
  ssh kevin@"$ip" <<'EOF'
echo "Connected to $(hostname)"
set -e

REQUIRED_PACKAGES=(
  cmake
  ninja-build
  pkgconf
  g++
  git
  libcamera-dev
  libavcodec-dev
  libavutil-dev
  libswscale-dev
  libavformat-dev
  libcjson-dev
)

is_installed() {
  dpkg -s "$1" >/dev/null 2>&1
}

missing=()
for pkg in "${REQUIRED_PACKAGES[@]}"; do
  if ! is_installed "$pkg"; then
    missing+=("$pkg")
  fi
done

if [ ${#missing[@]} -eq 0 ]; then
  echo "All dependencies already installed."
else
  echo "Installing:"
  printf '  - %s\n' "${missing[@]}"
  sudo apt update
  sudo apt install -y "${missing[@]}"
fi
EOF
}

build_uvgrtp() {
  ip=$1
  ssh kevin@"$ip" 'bash ./cameras_cpp/scripts/build_uvgrtp.sh'
}

build_binary() {
  ip=$1
  ssh kevin@"$ip" <<EOF
echo "Connected to \$(hostname)"
set -e
if [ "${CLEAN_BUILD:-false}" = "true" ]; then
  echo "  --clean: removing build/ entirely"
  rm -rf ./cameras_cpp/build
  rm -f ./cameras_cpp/.cmake_config_stamp
fi

# Skip cmake reconfigure if CMakeLists.txt unchanged.
# Reason: uvgRTP's configure_file regenerates include/uvgrtp/definitions.hh on
# every reconfigure, bumping its mtime. Ninja then sees every uvgRTP .o as
# out-of-date and rebuilds the whole library (~3 min). By skipping the
# reconfigure when nothing changed, ninja reports "no work to do".
NEW_HASH=\$( (cat ./cameras_cpp/CMakeLists.txt; ls ~/uvgrtp-v4.0.1/.built) 2>/dev/null | md5sum | awk '{print \$1}')
OLD_HASH=\$(cat ./cameras_cpp/.cmake_config_stamp 2>/dev/null || echo "none")
if [ "\$NEW_HASH" != "\$OLD_HASH" ] || [ ! -f ./cameras_cpp/build/build.ninja ]; then
  echo "  CMakeLists.txt changed or no build dir: running cmake reconfigure"
  cmake -S ./cameras_cpp -B ./cameras_cpp/build -G Ninja
  echo "\$NEW_HASH" > ./cameras_cpp/.cmake_config_stamp
else
  echo "  CMakeLists.txt unchanged: skipping cmake reconfigure"
fi
ninja -C ./cameras_cpp/build -j 2
EOF
}

setup_config_files() {
  ip=$1
  camera_id=$2
  scp "$CONFIG_FILE" kevin@"$ip":/home/kevin/system_config.json >/dev/null
  ssh kevin@"$ip" <<EOF
echo "Connected to \$(hostname)"
set -e
echo "CAMERA_ID=$camera_id" > camera.conf
echo "$CODE_VERSION" > /home/kevin/cameras_cpp/VERSION
EOF
}

install_service() {
  ip=$1
  ssh kevin@"$ip" <<'EOF'
echo "Connected to $(hostname)"
set -e
sudo cp /home/kevin/cameras_cpp/tennis-camera.service /etc/systemd/system/tennis-camera.service
sudo systemctl daemon-reload
sudo systemctl enable tennis-camera
sudo systemctl restart tennis-camera
EOF
}

setup_ntp() {
  ip=$1
  ssh kevin@"$ip" <<EOF
echo "Connected to \$(hostname)"
set -e

# chrony works with NetworkManager and supports a non-standard port, unlike
# systemd-timesyncd (which stays idle on these Pis because systemd-networkd is
# inactive). Installing chrony also removes systemd-timesyncd on Debian.
if ! command -v chronyd >/dev/null 2>&1; then
  sudo apt-get install -y chrony >/dev/null
fi

# Belt-and-suspenders: stop/disable systemd-timesyncd if still present.
if systemctl list-unit-files systemd-timesyncd.service >/dev/null 2>&1; then
  sudo systemctl disable --now systemd-timesyncd >/dev/null 2>&1 || true
fi

cat <<CHRONY | sudo tee /etc/chrony/chrony.conf >/dev/null
server ${CENTRAL_IP} port ${NTP_PORT} iburst
makestep 1 -1
CHRONY

sudo systemctl enable chrony >/dev/null 2>&1
sudo systemctl restart chrony

# Wait for the first sync attempt, then report.
sleep 6
echo "  time server: \$(chronyc tracking 2>/dev/null | grep -E 'Reference ID' | sed 's/^ *//')"
echo "  clock offset: \$(chronyc tracking 2>/dev/null | grep -E 'System time' | sed 's/^ *//')"
EOF
}

deploy_one() {
  local id=$1 position=$2 ip=$3 hostname=$4
  local t0=$SECONDS
  echo "Processing camera: ID=$id, Position=$position, IP=$ip, Hostname=$hostname"

  echo "  Copying cameras_cpp/ sources (excluding build/, .cache/)"
  rsync -a \
    --exclude='build' --exclude='build/' \
    --exclude='.cache' --exclude='.cache/' \
    --exclude='.cmake_config_stamp' \
    ./cameras_cpp/ kevin@"$ip":/home/kevin/cameras_cpp/

  if ! $SKIP_INSTALL; then
    echo "  Installing packages"
    install_packages "$ip"
  fi

  if ! $SKIP_BUILD; then
    echo "  Ensuring prebuilt uvgRTP"
    build_uvgrtp "$ip"
    echo "  Building binary"
    build_binary "$ip"
  fi

  echo "  Setting up config files"
  setup_config_files "$ip" "$id"

  echo "  Installing systemd service"
  install_service "$ip"

  echo "  Configuring NTP to central ($CENTRAL_IP:$NTP_PORT)"
  setup_ntp "$ip"

  echo "Camera $id ($position) - deploy complete in $((SECONDS - t0))s"
}

# Deploy every reachable camera. Pis build in parallel (each on its own CPU),
# one log per Pi; --serial runs them one at a time with output inline.
LOG_DIR=$(mktemp -d "${TMPDIR:-/tmp}/deploy_cameras_cpp.XXXXXX")
# Parallel indexed arrays (macOS ships bash 3.2: no associative arrays).
HOSTS=()
PIDS=()
LOGS=()
T_START=$SECONDS

while read -r obj; do
  id=$(echo "$obj" | jq -r '.id')
  position=$(echo "$obj" | jq -r '.position')
  ip=$(echo "$obj" | jq -r '.ip')
  hostname=$(echo "$obj" | jq -r '.hostname')

  if [[ -n "$TARGET_ID" && "$id" != "$TARGET_ID" ]]; then
    continue
  fi

  if [[ "$ip" == "null" || -z "$ip" ]]; then
    echo "skip: camera $id has no ip"
    continue
  fi

  if ! ping -c 1 -W 1 "$ip" >/dev/null 2>&1; then
    echo "skip: $hostname at $ip NOT reachable"
    continue
  fi

  if $SERIAL; then
    deploy_one "$id" "$position" "$ip" "$hostname"
    echo
  else
    log="$LOG_DIR/$hostname.log"
    # </dev/null: keep ssh in the background job from reading this loop's input.
    deploy_one "$id" "$position" "$ip" "$hostname" >"$log" 2>&1 </dev/null &
    HOSTS+=("$hostname")
    PIDS+=("$!")
    LOGS+=("$log")
    echo "started: $hostname ($ip) → $log"
  fi
done <<<"$CAMERAS"

if $SERIAL || [[ ${#PIDS[@]} -eq 0 ]]; then
  exit 0
fi

echo "waiting for ${#PIDS[@]} Pi(s)..."
FAILED=0
for i in "${!PIDS[@]}"; do
  if wait "${PIDS[$i]}"; then
    echo "  OK      ${HOSTS[$i]}: $(tail -n 1 "${LOGS[$i]}")"
  else
    echo "  FAILED  ${HOSTS[$i]} (last lines of ${LOGS[$i]}):"
    tail -n 15 "${LOGS[$i]}" | sed 's/^/          /'
    FAILED=$((FAILED + 1))
  fi
done
echo "total: $((SECONDS - T_START))s, logs in $LOG_DIR"
[[ $FAILED -eq 0 ]]
