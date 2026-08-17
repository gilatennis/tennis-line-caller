#!/bin/bash

# deploy_cameras_cpp.sh — Phase 1 deploy for cameras_cpp/.
# Mirrors deploy_cameras.sh structure. No systemd install (binary runs manually for now).

set -euo pipefail

SKIP_INSTALL=false
SKIP_BUILD=false
TARGET_ID=""
CONFIG_FILE="system_config.json"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-install-packages) SKIP_INSTALL=true; shift ;;
    --skip-build)            SKIP_BUILD=true; shift ;;
    --target=*)              TARGET_ID="${1#*=}"; shift ;;
    *)                       CONFIG_FILE="$1"; shift ;;
  esac
done

if ! command -v jq >/dev/null; then
  echo "error: jq not installed. Run: brew install jq"
  exit 1
fi

CAMERAS=$(jq -c '.cameras[]' "$CONFIG_FILE")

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
  libcamera-dev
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
  ssh kevin@"$ip" <<'EOF'
echo "Connected to $(hostname)"
set -e
rm -rf ./cameras_cpp/build
cmake -S ./cameras_cpp -B ./cameras_cpp/build -G Ninja
cmake --build ./cameras_cpp/build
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

  echo "  Copying cameras_cpp/"
  scp -r ./cameras_cpp kevin@"$ip":/home/kevin/ >/dev/null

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

  echo "Camera $id ($position) - deploy complete"
  echo
  echo
done <<< "$CAMERAS"