# Pi WiFi Setup

T2U Nano USB adapter → 5 GHz primary. Onboard Pi wifi → 2.4 GHz failover. Per-SSID interface binding via NetworkManager connection profiles.

Validated on Pi Zero 2 W, Pi OS Trixie, kernel `6.12.47+rpt-rpi-v8`.

## 1. Driver — lwfinger/rtw88

Use `lwfinger/rtw88`, **not** `aircrack-ng/rtl8812au` (deprecated, TP-Link AC600 regression).

From PI

```bash
sudo apt update
sudo apt install -y dkms git bc build-essential linux-headers-$(uname -r)

cd ~
git clone https://github.com/lwfinger/rtw88
cd rtw88
sudo dkms install $PWD            # ~10-15 min on Pi Zero 2 W
sudo make install_fw
sudo cp rtw88.conf /etc/modprobe.d/
```

The in-kernel `rtw88_*` modules conflict with DKMS — unload first if already loaded:

```bash
sudo modprobe -r rtw88_8821cu rtw88_8821c rtw88_usb rtw88_core 2>&1
sudo modprobe rtw_core
sudo modprobe rtw_8821au          # RTL8811AU/RTL8821AU driver
```

Autoload at boot:

```bash
printf 'rtw_core\nrtw_8821au\n' | sudo tee /etc/modules-load.d/rtw88.conf
sudo update-initramfs -u
```

Verify:

```bash
lsmod | grep rtw_8821au           # expect: rtw_8821au, rtw_8821a, rtw_88xxa, rtw_usb, rtw_core
ip link show                      # expect: wlan_24g (onboard) + wlan_5g (T2U Nano), after the installer + reboot
```

## 2. Run installer

From dev machine, copy the scripts to the Pi and SSH in:

```bash
scp -r scripts/wifi-setup/ kevin@<pi-ip>:/home/kevin/
ssh kevin@<pi-ip>
```

Then run the installer:

```bash
cd /home/kevin/wifi-setup
sudo ./setup-network-service.sh
```

The installer handles two cold-boot issues:

1. Module load order varies → kernel names `wlan0`/`wlan1` swap between reboots. The installer renames by driver to `wlan_24g`/`wlan_5g` (names the kernel never hands out, so the rename can't collide).
2. `rtw_8821au` doesn't reliably init the 5 GHz band on first probe.

It installs:

- `70-wifi-stable-names.rules` → `/etc/udev/rules.d/` (names by driver: `brcmfmac` → `wlan_24g`, `rtw_8821au` → `wlan_5g`)
- `rtw8812au-reload.service` → `/etc/systemd/system/` (forces 5 GHz band init)
- `network-setup.sh` → `/usr/local/bin/`
- `network-setup.service` → `/etc/systemd/system/`
- `network_config.txt` → `/boot/firmware/` (edit with your networks)

Then `systemctl daemon-reload`, `udevadm control --reload-rules`, enables both services, disables legacy `wifi-setup.service` if present, starts `network-setup.service`.

Reboot for udev rules and 5 GHz init to take effect.

### Interface naming

Names are pinned by **driver**, not MAC, so the same rules file works on every Pi and survives swapping adapters between Pis:

- `brcmfmac` (onboard, SDIO, 2.4 GHz only) → `wlan_24g`
- `rtw_8821au` (T2U Nano, USB) → `wlan_5g`

Don't name them `wlan0`/`wlan1`: the kernel assigns those first in random order, and udev can't rename `wlan0`→`wlan1` while the other radio holds `wlan1` (`Failed to rename network interface ... File exists`), so on some boots the names stay swapped and the 5 GHz profile lands on the 2.4 GHz-only radio.

## 3. Config

Edit `/boot/firmware/network_config.txt`:

```
SSID,password,priority,interface
```

| Field | Notes |
|---|---|
| `priority` | Integer; higher = tried first |
| `interface` | Optional, defaults to `wlan_24g`. Use `wlan_5g` for T2U Nano. Legacy `wlan0`/`wlan1` are mapped to these. |

Example for dev bench:

```
tennis-line-caller,Prostaff97,3,wlan_5g
Rumah-5G,rumah1234,2,wlan_5g
Rumah-2.4G,rumah1234,1,wlan_24g
```

The service waits up to 30 s for each interface to enumerate (handles T2U Nano driver load delay), then creates/updates NetworkManager connections. It sets `ipv4.route-metric` 100 on `wlan_5g` and 700 on `wlan_24g`: both radios are in the same subnet, so the metric decides which one carries outgoing traffic (RTP).

### Static IP

Configure **one** connection with a fixed IP. Leave other connections as DHCP (auto) — having static IPs on multiple connections in the same subnet causes DAD (Duplicate Address Detection) conflicts and one interface ends up with no IPv4.

Dev bench example (`wlan_5g` = 5 GHz primary):

```bash
sudo nmcli connection modify "Rumah-5G" \
    ipv4.method manual \
    ipv4.addresses 192.168.18.200/24 \
    ipv4.gateway 192.168.18.1
```

Leave `Rumah-2.4G` as DHCP — it's the failover on `wlan_24g`, no static IP needed. The failover takes a DHCP IP (likely `.201` or whatever the router assigns).

For production: configure static IP on `tennis-line-caller` instead (same shape, different IP per camera).

## 4. Verify

Reboot, then:

```bash
nmcli connection show --active
# Expect: Rumah-5G on wlan_5g, Rumah-2.4G on wlan_24g

iw dev wlan_5g link | grep freq    # expect: freq: 5745  (5 GHz)
iw dev wlan_24g link | grep freq   # expect: freq: 2437  (2.4 GHz)
ip route get 192.168.18.46         # expect: dev wlan_5g  (traffic leaves on 5 GHz)

ping -c 3 192.168.18.1             # 5 GHz: ~1-3 ms; 2.4 GHz: ~5-15 ms
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `disagrees about version of symbol module_layout` | Headers don't match running kernel. Use `linux-headers-$(uname -r)`, not the meta-package. Rebuild DKMS. |
| `duplicate symbol check_hw_ready` | Both in-kernel and DKMS rtw88 loaded. Unload in-kernel first. |
| `WARN: interface wlan_5g not present after 30s` | `rtw_8821au` not loaded. `sudo modprobe rtw_core rtw_8821au`, check `/etc/modules-load.d/rtw88.conf`. |
| 5 GHz not on cold boot | Check `systemctl status rtw8812au-reload.service`. If inactive, check service file permissions, and `journalctl -b \| grep "ordering cycle"`: the unit must not have `Before=network.target` (it runs after `network-setup.service`, which is after `network.target`), or systemd drops it every boot. Symptom: pi gets a DHCP address on 2.4 GHz instead of its static 5 GHz IP. |
| Interfaces named `wlan0`/`wlan1`, or 5 GHz profile on the onboard radio | `journalctl -b \| grep "Failed to rename"`. Check `/etc/udev/rules.d/70-wifi-stable-names.rules` names by driver to `wlan_24g`/`wlan_5g` (not `wlan0`/`wlan1`, which collide). `for n in /sys/class/net/wl*; do echo $n $(readlink $n/device/driver); done` shows which radio is which. |
| `wlan_5g` has no IPv4 / `ip addr` shows same IP on both interfaces | DAD conflict: static IP on multiple connections in same subnet. Reset the failover to DHCP: `sudo nmcli connection modify "Rumah-2.4G" ipv4.method auto ipv4.addresses "" ipv4.gateway ""` |

### Pi not detected at wifi router admin panel after static IP assignment

The raspberry pi boards may not be shown as connected in tp link's admin panel, after you assign a static ip address using `nmcli connection modify` command.
But they maybe connected. You can check sshing into them.
