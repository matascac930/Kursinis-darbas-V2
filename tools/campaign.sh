#!/bin/bash
# Pagrindine serijų kampanija: visos konfiguracijos, brokeris, burst (R2), watchdog (R3).
# Naudojimas (tmux viduje):  sudo tools/campaign.sh RUN [N]     pvz.:  sudo tools/campaign.sh r1 30
# Trukme ~1,7 val. Sustojus VM, bandymas kartojamas automatiskai (STALL).
RUN="${1:?nurodykite serijos ID, pvz. r1}"
N="${2:-30}"
[ "$(id -u)" = 0 ] || { echo "Reikia sudo"; exit 1; }
T=/opt/iot-gateway/tools; cd /opt/iot-gateway
mkdir -p results
exec > >(tee -a "results/campaign_$RUN.log") 2>&1
echo "== kampanija $RUN, N=$N, pradeta $(date -Is)"
$T/preflight.sh || { echo "Parengtis nepavyko, kampanija nepradeta"; exit 1; }
timedatectl set-ntp false 2>/dev/null || true
for cfg in sysd-100ms sysd-1s supervisor docker sysd-100ms-hard; do
    echo; echo "---- $cfg: tuščioji eiga ir SIGKILL ($(date +%T))"
    $T/use_config.sh "$cfg" > /dev/null || { echo "use_config nepavyko: $cfg"; exit 1; }
    sleep 20
    python3 $T/injector.py idle --cfg "$cfg" --run "$RUN" --seconds 300
    python3 $T/injector.py series --cfg "$cfg" --target collector --signal KILL -n "$N" --run "$RUN"
done
echo; echo "---- brokeris: SIGKILL ($(date +%T))"
$T/use_config.sh sysd-100ms > /dev/null; sleep 20
python3 $T/injector.py series --cfg sysd-100ms --target broker --signal KILL -n "$N" --run "$RUN" --no-resources
systemctl status mosquitto --no-pager | head -8 | $T/evidence.sh "R1-mosquitto-$RUN"
systemctl status iot-collector --no-pager | head -8 | $T/evidence.sh "R1-collector-$RUN"
echo; echo "---- R2: lūžių ciklo riba ($(date +%T))"
python3 $T/injector.py burst --cfg sysd-100ms --run "${RUN}b" --kills 10
{
    for i in 1 2 3 4 5 6 7 8; do systemctl kill -s SIGKILL iot-collector; sleep 0.3; done
    systemctl status iot-collector --no-pager | head -12
    journalctl -u iot-collector -n 15 --no-pager
    systemctl reset-failed iot-collector && systemctl start iot-collector
    systemctl is-active iot-collector
} 2>&1 | $T/evidence.sh "R2-failed-$RUN"
echo; echo "---- R3: watchdog, SIGSTOP ($(date +%T))"
$T/use_config.sh sysd-wd > /dev/null; sleep 20
python3 $T/injector.py series --cfg sysd-wd --target collector --signal STOP -n "$N" --settle 20 --run "$RUN"
journalctl -u iot-collector --no-pager | grep -E "Watchdog|Scheduled restart|Failed with" | tail -8 \
    | $T/evidence.sh "R3-watchdog-$RUN"
echo; echo "---- SIGSTOP be watchdog (Supervisor, Docker) ($(date +%T))"
for cfg in supervisor docker; do
    $T/use_config.sh "$cfg" > /dev/null; sleep 20
    python3 $T/injector.py series --cfg "$cfg" --signal STOP -n 5 --settle 20 --run "${RUN}s" --no-resources
done
$T/use_config.sh sysd-100ms > /dev/null
echo; echo "== kampanija $RUN baigta $(date -Is)"
echo "Toliau: python3 tools/analyze.py recovery --tmax-ms <Tmax> --wd-bound-ms <riba> ; analyze.py resources ; analyze.py plot --run $RUN"
