#!/bin/bash
# R15: automatiniai perkrovimai. Naudojimas: sudo tools/reboot_series.sh [N]   (numatyta N=6)
# VM persikraus N kartu; po kiekvieno paleidimo ~60 s iraso boot.csv (iot-boot-record.timer),
# po ~100 s iot-reboot-loop.service sprendzia, ar kartoti. Pabaigoje viskas isjungiama pati.
[ "$(id -u)" = 0 ] || { echo "Reikia sudo"; exit 1; }
N="${1:-6}"
R=/opt/iot-gateway/results
mkdir -p "$R"
echo 0 > "$R/reboot_count"
echo "$N" > "$R/reboot_target"
/opt/iot-gateway/tools/use_config.sh sysd-100ms > /dev/null
systemctl enable iot-boot-record.timer iot-reboot-loop.service
echo "Bus atlikta $N perkrovimu (~2 min kiekvienas). Prisijunkite po ~$((N*2+1)) min ir patikrinkite results/boot.csv."
echo "Nutraukti: sudo systemctl disable iot-reboot-loop.service iot-boot-record.timer"
sleep 5
systemctl reboot
