#!/bin/bash
# Perjungia collector realizacija. Naudojimas:
#   sudo use_config.sh sysd-100ms | sysd-1s | sysd-wd | sysd-100ms-hard | supervisor | docker
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Reikia sudo"; exit 1; }
cfg="${1:?nurodykite konfiguracija}"
ROOT=/opt/iot-gateway
DROP=/etc/systemd/system/iot-collector.service.d

# 1) sustabdome visas collector realizacijas
systemctl stop iot-collector.service iot-docker-events.service 2>/dev/null || true
systemctl stop supervisor.service 2>/dev/null || true
rm -f /etc/supervisor/conf.d/iot-collector.conf
if command -v docker >/dev/null 2>&1; then
    if systemctl is-active --quiet docker.service; then
        docker rm -f iot-collector >/dev/null 2>&1 || true
    fi
    systemctl stop docker.service docker.socket containerd.service 2>/dev/null || true
fi
rm -rf "$DROP"; mkdir -p "$DROP"

# 2) paleidziame pasirinkta
case "$cfg" in
  sysd-100ms|sysd-1s|sysd-wd|sysd-100ms-hard)
    install -m 0644 "$ROOT/systemd/dropins/$cfg.conf" "$DROP/10-config.conf"
    systemctl daemon-reload
    systemctl enable iot-collector.service
    systemctl restart iot-collector.service
    ;;
  supervisor)
    systemctl daemon-reload
    systemctl disable iot-collector.service 2>/dev/null || true
    install -m 0644 "$ROOT/supervisor/iot-collector.conf" /etc/supervisor/conf.d/iot-collector.conf
    systemctl start supervisor.service
    ;;
  docker)
    systemctl daemon-reload
    systemctl disable iot-collector.service 2>/dev/null || true
    systemctl start docker.service
    docker image inspect iot-collector:1 >/dev/null 2>&1 || {
        echo "Nera atvaizdo. Pirma: sudo docker build -t iot-collector:1 -f $ROOT/docker/Dockerfile $ROOT"
        exit 1; }
    systemctl restart iot-docker-events.service
    docker run -d --name iot-collector --restart=always --network host \
        --user "$(id -u iotgw):$(id -g iotgw)" --log-driver=journald \
        -v /var/lib/iot-gateway:/var/lib/iot-gateway \
        -e IOT_CFG=docker -e MQTT_HOST=127.0.0.1 iot-collector:1 >/dev/null
    ;;
  *) echo "Nezinoma konfiguracija: $cfg"; exit 1 ;;
esac
sleep 3
echo "== aktyvi konfiguracija: $cfg"
case "$cfg" in
  sysd-*) systemctl --no-pager status iot-collector.service | head -8 ;;
  supervisor) supervisorctl status ;;
  docker) docker ps --filter name=iot-collector ;;
esac
