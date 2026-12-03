#!/bin/bash
set -uo pipefail

CONFIG_FILE="/boot/firmware/network_config.txt"
LOG_FILE="/var/log/network-setup.log"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" >> "$LOG_FILE"; }

[[ $EUID -eq 0 ]] || { log "Must run as root"; exit 1; }
[[ -f "$CONFIG_FILE" ]] || { log "Config not found: $CONFIG_FILE"; exit 1; }

for i in {1..10}; do
    systemctl is-active NetworkManager >/dev/null 2>&1 && break
    sleep 1
done

wait_for_iface() {
    local iface="$1"
    for i in {1..30}; do
        [[ -d "/sys/class/net/$iface" ]] && return 0
        sleep 1
    done
    return 1
}

while IFS=',' read -r ssid password priority iface || [[ -n "$ssid" ]]; do
    [[ -z "$ssid" || "$ssid" =~ ^# ]] && continue

    ssid=$(echo "$ssid" | xargs)
    password=$(echo "$password" | xargs)
    priority=$(echo "$priority" | xargs)
    iface=$(echo "${iface:-wlan_24g}" | xargs)
    # Legacy names from before 70-wifi-stable-names.rules used wlan_24g/wlan_5g.
    case "$iface" in wlan0) iface=wlan_24g ;; wlan1) iface=wlan_5g ;; esac

    if [[ -z "$password" || ! "$priority" =~ ^[0-9]+$ ]]; then
        log "WARN: malformed line for '$ssid', skipping"
        continue
    fi

    if ! wait_for_iface "$iface"; then
        log "WARN: interface $iface not present after 30s, skipping '$ssid'"
        continue
    fi

    # Both radios sit in the same subnet, so the route metric decides which one
    # carries outgoing traffic (RTP). Lower wins: prefer the 5 GHz USB adapter.
    if [[ "$iface" == "wlan_5g" ]]; then metric=100; else metric=700; fi

    if nmcli -t -f NAME connection show | grep -qxF "$ssid"; then
        log "Updating '$ssid' on $iface (priority=$priority)"
        nmcli connection modify "$ssid" \
            wifi-sec.key-mgmt wpa-psk \
            wifi-sec.psk "$password" \
            connection.autoconnect yes \
            connection.autoconnect-priority "$priority" \
            connection.interface-name "$iface" \
            ipv4.route-metric "$metric"
    else
        log "Creating '$ssid' on $iface (priority=$priority)"
        nmcli connection add \
            type wifi \
            con-name "$ssid" \
            ifname "$iface" \
            ssid "$ssid" \
            wifi-sec.key-mgmt wpa-psk \
            wifi-sec.psk "$password" \
            connection.autoconnect yes \
            connection.autoconnect-priority "$priority" \
            ipv4.route-metric "$metric"
    fi
done < "$CONFIG_FILE"

highest=$(nmcli -t -f NAME,AUTOCONNECT-PRIORITY connection show \
    | awk -F: '$2 ~ /^[0-9]+$/ {print $1":"$2}' \
    | sort -t: -k2 -nr | head -n1 | cut -d: -f1)
if [[ -n "$highest" ]]; then
    log "Activating highest priority: $highest"
    nmcli connection up "$highest" >> "$LOG_FILE" 2>&1
fi

log "Network setup completed"