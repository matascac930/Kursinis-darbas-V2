# IoT Gateway: systemd atsparumo eksperimento stendas

Kursinio darbo „Linux OS tinklo ir sisteminių tarnybų (systemd) pritaikymas IoT Gateway
funkcionalumui užtikrinti“ praktinė dalis. Skirta Debian 13 virtualiai mašinai (VirtualBox).

## Greita pradžia

    sudo apt update && sudo apt install -y mosquitto mosquitto-clients python3-paho-mqtt \
        python3-matplotlib supervisor docker.io tmux unzip
    unzip iot-gateway-kit.zip && cd iot-gateway
    sudo ./install.sh
    sudo /opt/iot-gateway/tools/use_config.sh sysd-100ms

VM sustojimai (pvz., užmigo kompiuteris) aptinkami automatiškai: `injector.py series` kartoja bandymą, kol bus N tinkamų.
Pilną eksperimento eigą žr. „IoT_Gateway_eksperimento_planas.pdf“.

## Komponentai

| Failas | Paskirtis | Reikalavimai |
|---|---|---|
| src/simulator.py | siunčia matavimą kas 2 s (seq, laiko žymė) | R9 |
| src/collector.py | MQTT prenumeratorius, saugo CSV, sd_notify, watchdog | R9, R3, R11 |
| src/observer.py | nepriklausomas stebėtojas prarastoms žinutėms | R7 |
| tools/injector.py | SIGKILL / SIGSTOP serijos, burst, idle | R1–R4, R8 |
| tools/analyze.py | laikai iš journald, statistika, ištekliai, grafikai | R4, R5, R7, R10, R14 |
| tools/resource_logger.py | cgroup v2 CPU/RAM mėginiai | R5 |
| tools/check_baseline.py | bazinė serija be gedimų | R9 |
| tools/clock_check.py | laikrodžio / žurnalo žymių tikslumas | R13 |
| tools/boot_record.py | paleidimo laikai po perkrovimo | R15 |
| tools/use_config.sh | perjungia sysd-* / supervisor / docker | R11, R17 |
| tools/preflight.sh | parengties patikra prieš serijas | visi |
| tools/baseline.sh | bazinė serija be gedimų (~13 min) | R9, R8 |
| tools/pilot.sh | pilotinis bandymas p1 (~25 min) | R4, R8 |
| tools/campaign.sh | visa pagrindinė kampanija: `sudo tools/campaign.sh r1 30` (~1,7 val.) | R1–R5, R7, R11, R17 |
| tools/reboot_series.sh | automatiniai perkrovimai (R15) | R15 |
| tools/evidence.sh | prideda komandų išvestį prie results/evidence.txt | visi (įrodymai) |
| systemd/*, supervisor/*, docker/* | tarnybų ir alternatyvų konfigūracijos | R1–R3, R16 |

## Konfigūracijos

| Kodas | Aprašas |
|---|---|
| sysd-100ms | systemd, Restart=always, RestartSec=100ms |
| sysd-1s | systemd, RestartSec=1s |
| sysd-wd | systemd, RestartSec=100ms, WatchdogSec=2s |
| sysd-100ms-hard | kaip sysd-100ms + sandboxing direktyvos (R16) |
| supervisor | Supervisor, autorestart=true |
| docker | Docker, --restart=always |

## Įvykių schema (journald)

Visi eksperimento įvykiai spausdinami eilutėmis `IOTEVT <TIPAS> key=value ...`; laikas
`mono_us` = CLOCK_MONOTONIC mikrosekundėmis (tas pats laikrodis kaip journald
`__MONOTONIC_TIMESTAMP`).

- `KILL` (injektorius): signalas išsiųstas, `mono_us` ir `real_ns` paimti prieš signalą.
- `START` (collector): procesas pradėjo vykdyti kodą.
- `READY` (collector, observer): MQTT prenumerata aktyvi (funkcinis atsistatymas).
- `CHECK` (injektorius): po `settle` s patikrinta, ar PID pasikeitė.

## Laikų apibrėžtys

- Aptikimas = valdiklio reakcija − signalo siuntimas (systemd „Main process exited“,
  Supervisor „exited: collector“, Docker `die` įvykis).
- Atstatymas = naujo proceso START − aptikimas.
- Atsistatymo laikas (iš viso) = naujo proceso START − signalo siuntimas.
- Funkcinis atsistatymas = READY − signalo siuntimas.
- Prarastos žinutės = per langą [kill, kill + settle − 1 s] išsiųstos (sim_sent.csv), bet
  neišsaugotos (collector_*.csv) / negautos stebėtojo (observer.csv).

## Duomenų failai

`/var/lib/iot-gateway/`: sim_sent.csv, observer.csv, collector_<cfg>.csv.
`/opt/iot-gateway/results/`: res_*.csv, recovery_runs.csv, recovery_summary.csv, summary.md,
resources_summary.csv, baseline_*.json, boot.csv, clock_check.json, journal_export.jsonl.
