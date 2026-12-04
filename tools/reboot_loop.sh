#!/bin/bash
# Kviecia iot-reboot-loop.service po kiekvieno paleidimo (zr. reboot_series.sh).
R=/opt/iot-gateway/results
[ -f "$R/reboot_target" ] || exit 0
T=$(cat "$R/reboot_target")
C=$(cat "$R/reboot_count" 2>/dev/null || echo 0)
sleep 100                              # laukiame, kol timer (60 s) irasys paleidima
C=$((C+1))
echo "$C" > "$R/reboot_count"
if [ "$C" -lt "$T" ]; then
    systemctl reboot
else
    systemctl disable iot-reboot-loop.service iot-boot-record.timer
    rm -f "$R/reboot_target"
    logger -t iot-reboot-loop "perkrovimu serija baigta: $C paleidimu"
fi
