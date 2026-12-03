#!/bin/bash
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "Run as root (sudo)"; exit 1; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

mkdir -p /var/log

if [[ ! -f /boot/firmware/network_config.txt ]]; then
    echo "Creating default network_config.txt..."
    cp "$SCRIPT_DIR/network_config.txt" /boot/firmware/network_config.txt
    echo "Edit /boot/firmware/network_config.txt with your networks"
fi

echo "Installing network-setup.sh..."
cp "$SCRIPT_DIR/network-setup.sh" /usr/local/bin/
chmod +x /usr/local/bin/network-setup.sh

echo "Installing network-setup.service..."
cp "$SCRIPT_DIR/network-setup.service" /etc/systemd/system/
chmod 644 /etc/systemd/system/network-setup.service

echo "Installing 70-wifi-stable-names.rules (names by driver: brcmfmac->wlan_24g, rtw_8821au->wlan_5g)..."
cp "$SCRIPT_DIR/70-wifi-stable-names.rules" /etc/udev/rules.d/
chmod 644 /etc/udev/rules.d/70-wifi-stable-names.rules

echo "Installing rtw8812au-reload.service (5GHz init fix)..."
cp "$SCRIPT_DIR/rtw8812au-reload.service" /etc/systemd/system/
chmod 644 /etc/systemd/system/rtw8812au-reload.service

systemctl daemon-reload
udevadm control --reload-rules

if systemctl list-unit-files wifi-setup.service >/dev/null 2>&1; then
    echo "Disabling legacy wifi-setup.service..."
    systemctl disable wifi-setup.service || true
    systemctl stop wifi-setup.service || true
fi

echo "Enabling network-setup.service..."
systemctl enable network-setup.service

echo "Enabling rtw8812au-reload.service..."
systemctl enable rtw8812au-reload.service

systemctl start network-setup.service

echo ""
echo "Installation complete!"
echo "Logs: /var/log/network-setup.log"
echo "Config: /boot/firmware/network_config.txt"
echo ""
echo "Reboot required for udev rules and 5GHz init to take effect."
