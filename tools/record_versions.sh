#!/bin/bash
# Surenka stendo versijas ir parametrus (R6, R12). Naudojimas: sudo record_versions.sh
OUT=/opt/iot-gateway/results/versions.txt
mkdir -p /opt/iot-gateway/results
{
echo "== data: $(date -Is)"
head -4 /etc/os-release
uname -a
systemctl --version | head -2
echo "== CPU / RAM"; nproc; free -m | head -2
echo "== paketai"
dpkg-query -W -f='${Package} ${Version}\n' systemd mosquitto python3 python3-paho-mqtt \
    supervisor docker.io containerd 2>/dev/null
python3 --version
echo "== laikas"; timedatectl | head -8
echo "== cgroup tipas (tikimasi cgroup2fs)"; stat -fc %T /sys/fs/cgroup
echo "== journald"; journalctl --disk-usage; journalctl --list-boots | tail -3
} | tee "$OUT"
