#!/bin/bash
# Parengties patikra pries serijas. Naudojimas: sudo tools/preflight.sh
ok=1
chk() {   # chk "aprasas" "komanda" "ka daryti"
    if bash -c "$2" >/dev/null 2>&1; then echo "[OK]     $1"
    else echo "[KLAIDA] $1  ->  $3"; ok=0; fi
}
warn() {  # warn "aprasas" "komanda" "pastaba"
    if bash -c "$2" >/dev/null 2>&1; then echo "[OK]     $1"
    else echo "[ISPEJ.] $1  ->  $3"; fi
}
chk  "vykdoma kaip root" '[ "$(id -u)" = 0 ]' "paleiskite: sudo -i"
chk  "kodas /opt/iot-gateway" '[ -x /opt/iot-gateway/tools/injector.py ]' "paleiskite sudo ./install.sh"
chk  "mosquitto veikia" 'systemctl is-active --quiet mosquitto' "systemctl status mosquitto"
chk  "iot-simulator veikia" 'systemctl is-active --quiet iot-simulator' "systemctl status iot-simulator"
chk  "iot-observer veikia" 'systemctl is-active --quiet iot-observer' "systemctl status iot-observer"
chk  "cgroup v2" '[ "$(stat -fc %T /sys/fs/cgroup)" = cgroup2fs ]' "reikia cgroup2fs (Debian 13 turi buti)"
chk  "pastovus zurnalas" '[ -d /var/log/journal ]' "sudo ./install.sh arba mkdir /var/log/journal"
chk  "zurnalas skaitomas" 'journalctl -n 1 --no-pager | grep -q .' "pridekite naudotoja i grupe systemd-journal"
chk  "laisvos vietos > 2 GB" '[ "$(df --output=avail -k / | tail -1)" -gt 2000000 ]' "isvalykite diska"
chk  "supervisor idiegtas" 'command -v supervisorctl' "sudo apt install -y supervisor"
chk  "docker idiegtas" 'command -v docker' "sudo apt install -y docker.io"
chk  "python3-paho-mqtt" 'python3 -c "import paho.mqtt"' "sudo apt install -y python3-paho-mqtt"
chk  "simuliatorius rasa duomenis" \
     'a=$(wc -l < /var/lib/iot-gateway/sim_sent.csv); sleep 5; b=$(wc -l < /var/lib/iot-gateway/sim_sent.csv); [ "$b" -gt "$a" ]' \
     "systemctl restart iot-simulator"
if command -v docker >/dev/null 2>&1; then
    systemctl start docker.service
    chk "docker atvaizdas iot-collector:1" 'docker image inspect iot-collector:1' \
        "sudo docker build -t iot-collector:1 -f /opt/iot-gateway/docker/Dockerfile /opt/iot-gateway"
    systemctl stop docker.service docker.socket containerd.service
fi
warn "NTP isjungtas (tikslesniam laikui)" 'timedatectl show -p NTP --value | grep -qi no' "timedatectl set-ntp false (jei komanda palaikoma)"
echo
echo "PRIMINIMAS: kompiuteris (host) neturi uzmigti: Windows: powercfg /change standby-timeout-ac 0"
if [ "$ok" = 1 ]; then echo "PARENGTIS: VISKAS GERAI"; exit 0; else echo "PARENGTIS: YRA KLAIDU (zr. aukščiau)"; exit 1; fi
