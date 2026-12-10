"""Stream one camera at a time to this machine and read its on-Pi fps + CPU.

Usage: python fps_probe.py 201 202 203 ...
"""

import json
import socket
import subprocess
import sys
import time

CTRL = 6000


def send(sock, ip, msg):
    sock.sendto(msg, (ip, CTRL))


def status(sock, ip):
    send(sock, ip, b"discover")
    end = time.time() + 1.5
    while time.time() < end:
        try:
            data, addr = sock.recvfrom(65535)
        except socket.timeout:
            continue
        if addr[0] == ip:
            try:
                return json.loads(data)
            except Exception:
                pass
    return None


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(0.3)
    for last in sys.argv[1:]:
        ip = f"192.168.18.{last}"
        send(sock, ip, b"play")
        time.sleep(4)
        status(sock, ip)  # first sample primes the fps meter
        top = (
            subprocess.run(
                [
                    "ssh",
                    "-o",
                    "BatchMode=yes",
                    "-o",
                    "ConnectTimeout=5",
                    f"kevin@{ip}",
                    "top -b -n 2 -d 3 | grep -E '^%Cpu|cameras_cpp' | tail -2",
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            .stdout.strip()
            .replace("\n", " || ")
        )
        s = status(sock, ip) or {}
        send(sock, ip, b"stop")
        print(f"{ip}: on-Pi fps={s.get('fps')}  | {top}")
        time.sleep(1)


if __name__ == "__main__":
    main()
