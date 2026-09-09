#!/bin/bash

# deploy_cameras_cpp.sh — Phase 1 deploy for cameras_cpp/.
# Mirrors deploy_cameras.sh structure.

set -euo pipefail

SKIP_INSTALL=false
SKIP_BUILD=false
CLEAN_BUILD=false
TARGET_ID=""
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
NEW_HASH=\$( (md5sum ./cameras_cpp/CMakeLists.txt 2>/dev/null | awk '{print \$1}') || echo "none")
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

while read -r obj; do
  id=$(echo "$obj" | jq -r '.id')
  position=$(echo "$obj" | jq -r '.position')
  port=$(echo "$obj" | jq -r '.port')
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
    echo "  Building binary"
    build_binary "$ip"
  fi

  echo "  Setting up config files"
  setup_config_files "$ip" "$id"

  echo "  Installing systemd service"
  install_service "$ip"

  echo "  Configuring NTP to central ($CENTRAL_IP:$NTP_PORT)"
  setup_ntp "$ip"

  echo "Camera $id ($position) - deploy complete"
  echo
  echo
done <<<"$CAMERAS"