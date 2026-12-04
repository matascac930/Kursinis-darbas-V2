#!/usr/bin/env python3
"""Paleidimo po perkrovimo įrašas (R15): systemd-analyze laikai, tarnybų paleidimo tvarka
ir momentas, kada collector tapo funkcionalus. Kiekvienas paleidimas prideda eilutę boot.csv.
Dažniausiai kviečiamas automatiškai (iot-boot-record.timer) praėjus 60 s po paleidimo."""
import argparse, csv, json, os, re, subprocess

RESULTS_DIR = os.environ.get("RESULTS_DIR", "/opt/iot-gateway/results")
FIELDS = ["n", "boot_id", "kernel_s", "userspace_s", "total_s", "mosquitto_started_s",
          "collector_start_s", "collector_ready_s", "collector_started_unit_s", "order"]


def sh(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def to_seconds(text):
    """'1min 2.5s', '345ms', '1.234s' -> sekundės."""
    total = 0.0
    for val, unit in re.findall(r"(\d+(?:\.\d+)?)(min|ms|s)\b", text):
        total += float(val) * {"min": 60.0, "ms": 0.001, "s": 1.0}[unit]
    return round(total, 3)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int)
    p.add_argument("--auto", action="store_true")
    a = p.parse_args()
    os.makedirs(RESULTS_DIR, exist_ok=True)
    csv_path = os.path.join(RESULTS_DIR, "boot.csv")
    old = []
    if os.path.exists(csv_path):
        with open(csv_path, newline="") as f:
            old = list(csv.DictReader(f))
    boot_id = open("/proc/sys/kernel/random/boot_id").read().strip()[:8]
    if any(r["boot_id"] == boot_id for r in old):
        print("Šis paleidimas jau įrašytas.")
        return
    n = a.n if a.n else len(old) + 1
    line = [l for l in sh(["systemd-analyze", "time"]).splitlines() if "Startup finished" in l]
    kernel = user = total = ""
    if line:
        txt = line[0]
        mk = re.search(r"in (.*?)\(kernel\)", txt)
        mu = re.search(r"\+\s*([^+=]*?)\(userspace\)", txt)
        mt = re.search(r"=\s*(.*)$", txt)
        kernel = to_seconds(mk.group(1).split("+")[-1]) if mk else ""
        user = to_seconds(mu.group(1)) if mu else ""
        total = to_seconds(mt.group(1)) if mt else ""
    ev = {}
    jr = subprocess.run(["journalctl", "-b", "0", "-o", "json", "--no-pager",
                         "--output-fields=MESSAGE"], capture_output=True, text=True).stdout
    for l in jr.splitlines():
        d = json.loads(l)
        m = d.get("MESSAGE") if isinstance(d.get("MESSAGE"), str) else ""
        t = int(d["__MONOTONIC_TIMESTAMP"]) / 1e6
        if m.startswith("Started mosquitto.service"):
            ev.setdefault("mosq", t)
        elif m.startswith("Started iot-collector.service"):
            ev.setdefault("unit", t)
        elif "IOTEVT START svc=collector" in m:
            ev.setdefault("start", float(re.search(r"mono_us=(\d+)", m).group(1)) / 1e6)
        elif "IOTEVT READY svc=collector" in m:
            ev.setdefault("ready", float(re.search(r"mono_us=(\d+)", m).group(1)) / 1e6)
    order = " < ".join(k for k, _ in sorted(((k, v) for k, v in ev.items()), key=lambda x: x[1]))
    row = {"n": n, "boot_id": boot_id, "kernel_s": kernel, "userspace_s": user, "total_s": total,
           "mosquitto_started_s": round(ev.get("mosq", 0), 3) or "",
           "collector_start_s": round(ev.get("start", 0), 3) or "",
           "collector_ready_s": round(ev.get("ready", 0), 3) or "",
           "collector_started_unit_s": round(ev.get("unit", 0), 3) or "", "order": order}
    new = not old
    with open(csv_path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    with open(os.path.join(RESULTS_DIR, f"boot_{n}_analyze.txt"), "w") as f:
        f.write(sh(["systemd-analyze", "time"]) + "\n")
        f.write(sh(["systemd-analyze", "critical-chain", "iot-collector.service"]) + "\n")
        f.write("\n".join(sh(["systemd-analyze", "blame"]).splitlines()[:20]) + "\n")
    print(row)


if __name__ == "__main__":
    main()
