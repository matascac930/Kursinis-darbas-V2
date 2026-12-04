#!/bin/bash
# Bazine serija be gedimu (R9, R8). Naudojimas: sudo tools/baseline.sh   (trunka ~13 min)
[ "$(id -u)" = 0 ] || { echo "Reikia sudo"; exit 1; }
T=/opt/iot-gateway/tools
timedatectl set-ntp false 2>/dev/null || true
$T/use_config.sh sysd-100ms > /dev/null
echo "Laukiama 12 min, kad matavimo langas butu pilnas..."
sleep 720
python3 $T/check_baseline.py --cfg sysd-100ms --seconds 600
systemd-cgtop -b -n 3 -d 2 | head -15 | $T/evidence.sh R5-cgtop
top -b -n 1 | head -12 | $T/evidence.sh R5-top
