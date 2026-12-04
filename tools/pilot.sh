#!/bin/bash
# Pilotinis bandymas (nustato Tmax, N, R3 paklaida). Naudojimas: sudo tools/pilot.sh   (~25 min)
[ "$(id -u)" = 0 ] || { echo "Reikia sudo"; exit 1; }
T=/opt/iot-gateway/tools; cd /opt/iot-gateway
mkdir -p results
exec > >(tee -a results/pilot.log) 2>&1
echo "== pilotas p1, pradetas $(date -Is)"
$T/preflight.sh || { echo "Parengtis nepavyko"; exit 1; }
timedatectl set-ntp false 2>/dev/null || true
for cfg in sysd-100ms sysd-1s supervisor docker; do
    echo "---- $cfg ($(date +%T))"
    $T/use_config.sh "$cfg" > /dev/null || exit 1
    sleep 15
    python3 $T/injector.py series --cfg "$cfg" --target collector --signal KILL -n 10 --run p1 --no-resources
done
echo "---- sysd-wd SIGSTOP ($(date +%T))"
$T/use_config.sh sysd-wd > /dev/null || exit 1
sleep 15
python3 $T/injector.py series --cfg sysd-wd --target collector --signal STOP -n 10 --settle 20 --run p1 --no-resources
$T/use_config.sh sysd-100ms > /dev/null
python3 $T/analyze.py recovery
python3 $T/analyze.py suggest --run p1
echo "== pilotas baigtas $(date -Is). Atidarykite results/summary.md ir nustatykite Tmax, N, R3 paklaida (PDF 6 skyrius)."
