#!/bin/bash

SKIP_INSTALL=false
SKIP_BUILD=false
CONFIG_FILE="system_config.json"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-install-packages) SKIP_INSTALL=true; shift ;;
    --skip-build) SKIP_BUILD=true; shift ;;
    *) CONFIG_FILE="$1"; shift ;;
  esac
done

CAMERAS=$(jq -r '.cameras' "$CONFIG_FILE")
# echo $CAMERAS

# EOF has to be first column, no indentation, else will error
install_packages() {
  # TODO: add error handling if no internet
  ip=$1
  ssh kevin@"$ip" <<'EOF'
echo "Connected to $(hostname)"
set -e

REQUIRED_PACKAGES=(
  cmake
  ninja-build
  pkgconf
  clang
  gstreamer1.0-tools
  gstreamer1.0-plugins-base
  gstreamer1.0-plugins-good
  gstreamer1.0-plugins-bad
  gstreamer1.0-plugins-ugly
  gstreamer1.0-libcamera
  libgstreamer1.0-dev
  libgstreamer-plugins-base1.0-dev
  libconfig-dev
  libcjson1 libcjson-dev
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
  echo "Installing missing dependencies:"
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
rm -rf ./cameras/build
cmake -S ./cameras -B ./cameras/build -G Ninja
cmake --build ./cameras/build
EOF
}

install_service() {
  ip=$1
  ssh kevin@"$ip" <<'EOF'
echo "Connected to $(hostname)"
set -e
sudo cp /home/kevin/cameras/tennis-camera.service /etc/systemd/system/tennis-camera.service
sudo systemctl daemon-reload
sudo systemctl enable tennis-camera
sudo systemctl restart tennis-camera
EOF
}

setup_config_files() {
  ip=$1
  camera_id=$2
  scp "$CONFIG_FILE" kevin@"$ip":/home/kevin/system_config.json >/dev/null 2>&1
  ssh kevin@"$ip" <<EOF
echo "Connected to \$(hostname)"
set -e
echo "CAMERA_ID=$camera_id" > camera.conf
EOF
}

echo "$CAMERAS" | jq -c '.[]' | while read -r obj; do
  # Extract values
  id=$(echo "$obj" | jq -r '.id')
  position=$(echo "$obj" | jq -r '.position')
  port=$(echo "$obj" | jq -r '.port')
  ip=$(echo "$obj" | jq -r '.ip')
  hostname=$(echo "$obj" | jq -r '.hostname')

  # TODO: do some validations

  if [[ "$ip" != "null" ]]; then
    if ! ping -c 1 -W 1 "$ip" >/dev/null 2>&1; then
      echo "$hostname at $ip is NOT reachable"
      continue
    fi

    # Perform actions
    echo "Processing camera: ID=$id, Position=$position, Port=$port, IP=$ip, Hostname=$hostname"

    echo "Copying source code"
    scp -r ./cameras kevin@"$ip":/home/kevin >/dev/null 2>&1

    if ! $SKIP_INSTALL; then
      echo "Installing packages"
      install_packages "$ip"
    fi

    if ! $SKIP_BUILD; then
      echo "Building binary"
      build_binary "$ip"
    fi

    echo "Setting up config files"
    setup_config_files "$ip" "$id"

    echo "Installing systemd service"
    install_service "$ip"

    echo "Camera $id - Deployment completed.."
    echo "  "
    echo "  "
  fi

done
