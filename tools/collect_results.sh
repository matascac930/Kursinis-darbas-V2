#!/bin/bash
# Surenka rezultatus i viena archyva faila naudotojo namu kataloge. Naudojimas: sudo collect_results.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Reikia sudo"; exit 1; }
R=/opt/iot-gateway/results
U="${SUDO_USER:-root}"
OUT="$(getent passwd "$U" | cut -d: -f6)/iot-results-$(date +%Y%m%d-%H%M).tar.gz"
python3 /opt/iot-gateway/tools/analyze.py recovery > /dev/null 2>&1 || true
python3 /opt/iot-gateway/tools/analyze.py resources > /dev/null 2>&1 || true
{ systemctl cat iot-collector.service mosquitto.service; echo; \
  systemd-analyze security iot-collector.service --no-pager 2>/dev/null | tail -5; \
} > "$R/unit_snapshot.txt" 2>&1 || true
cd /
tar czf "$OUT" opt/iot-gateway/results var/lib/iot-gateway/*.csv
chown "$U":"$U" "$OUT"
echo "Archyvas: $OUT"
