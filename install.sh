#!/bin/bash
# Diegia IoT Gateway eksperimento stenda Debian 13 VM. Paleisti: sudo ./install.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Paleiskite: sudo ./install.sh"; exit 1; }
SRC="$(cd "$(dirname "$0")" && pwd)"
DST=/opt/iot-gateway

id iotgw >/dev/null 2>&1 || useradd --system --home-dir /var/lib/iot-gateway \
    --shell /usr/sbin/nologin iotgw
if [ -n "${SUDO_USER:-}" ] && id "$SUDO_USER" >/dev/null 2>&1; then
    usermod -aG systemd-journal "$SUDO_USER"
    echo "Naudotojas $SUDO_USER pridetas i grupe systemd-journal: atsijunkite ir prisijunkite is naujo."
fi
install -d -o iotgw -g iotgw -m 0755 /var/lib/iot-gateway
install -d -m 0755 "$DST" "$DST/results"
[ "$SRC" = "$DST" ] || cp -a "$SRC"/. "$DST"/
chmod +x "$DST"/tools/*.py "$DST"/tools/*.sh "$DST"/src/*.py

install -m 0644 "$DST"/systemd/iot-*.service "$DST"/systemd/iot-boot-record.timer /etc/systemd/system/
install -d /etc/systemd/journald.conf.d
install -m 0644 "$DST/systemd/journald-iot.conf" /etc/systemd/journald.conf.d/iot.conf
install -d /etc/systemd/system/mosquitto.service.d
install -m 0644 "$DST/systemd/mosquitto-override.conf" /etc/systemd/system/mosquitto.service.d/override.conf
install -m 0644 "$DST/mosquitto/iot.conf" /etc/mosquitto/conf.d/iot.conf

mkdir -p /var/log/journal
systemd-tmpfiles --create --prefix /var/log/journal
systemctl restart systemd-journald
systemctl daemon-reload

# Alternatyvos neturi veikti fone: jas paleidzia use_config.sh tik prireikus
systemctl disable --now supervisor.service docker.service docker.socket containerd.service \
    2>/dev/null || true

systemctl enable --now mosquitto.service
systemctl restart mosquitto.service
systemctl enable --now iot-simulator.service iot-observer.service
echo "Baigta. Atsijunkite ir prisijunkite is naujo (zurnalo grupe), tada: sudo $DST/tools/preflight.sh"
