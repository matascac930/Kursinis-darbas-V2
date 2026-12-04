#!/usr/bin/env python3
"""VM laikrodžio ir laiko žymių tikslumo patikra (R13). Reikia sudo (skaito journald).

1. laikrodžių skyra ir vieno nuskaitymo kaina;
2. CLOCK_MONOTONIC ir CLOCK_MONOTONIC_RAW nuokrypis per --drift-seconds (NTP slinkimas, ppm);
3. journald laiko žymės vėlinimas: procesas siunčia žinutę į /dev/log įrašydamas savo
   CLOCK_MONOTONIC, o iš žurnalo skaitoma __MONOTONIC_TIMESTAMP; skirtumas = žymės paklaida."""
import argparse, json, os, socket, statistics, subprocess, time

RESULTS_DIR = os.environ.get("RESULTS_DIR", "/opt/iot-gateway/results")


def mono_us():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--drift-seconds", type=int, default=60)
    p.add_argument("--samples", type=int, default=200)
    a = p.parse_args()
    res = {"resolution_ns": {
        "CLOCK_MONOTONIC": int(time.clock_getres(time.CLOCK_MONOTONIC) * 1e9),
        "CLOCK_REALTIME": int(time.clock_getres(time.CLOCK_REALTIME) * 1e9)}}
    reads = [time.clock_gettime_ns(time.CLOCK_MONOTONIC) for _ in range(100000)]
    deltas = [b - c for c, b in zip(reads, reads[1:]) if b > c]
    res["read_cost_ns_min_step"] = min(deltas) if deltas else None
    m0 = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
    r0 = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
    time.sleep(a.drift_seconds)
    m1 = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
    r1 = time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)
    res["drift_monotonic_vs_raw_ppm"] = round(((m1 - m0) - (r1 - r0)) / (r1 - r0) * 1e6, 3)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    s.connect("/dev/log")
    sent = {}
    for i in range(a.samples):
        t = mono_us()
        sent[i] = t
        s.send(f"<14>iot-clock: CLK i={i} mono_us={t}".encode())
        time.sleep(0.02)
    s.close()
    time.sleep(1.5)
    out = subprocess.run(["journalctl", "-t", "iot-clock", "-o", "json", "--no-pager",
                          "--output-fields=MESSAGE", "-n", str(a.samples * 2)],
                         capture_output=True, text=True).stdout.splitlines()
    lat = []
    for line in out:
        d = json.loads(line)
        parts = dict(x.split("=") for x in d["MESSAGE"].split()[1:] if "=" in x)
        if int(parts.get("i", -1)) in sent and int(parts["mono_us"]) == sent[int(parts["i"])]:
            lat.append(int(d["__MONOTONIC_TIMESTAMP"]) - int(parts["mono_us"]))
    if lat:
        lat.sort()
        res["journal_timestamp_delay_us"] = {
            "n": len(lat), "mean": round(statistics.fmean(lat), 1), "median": statistics.median(lat),
            "p95": lat[int(0.95 * (len(lat) - 1))], "min": lat[0], "max": lat[-1]}
    ts = subprocess.run(["timedatectl", "timesync-status"], capture_output=True, text=True)
    res["timesync_status"] = (ts.stdout or ts.stderr).strip().splitlines()[:12]
    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(os.path.join(RESULTS_DIR, "clock_check.json"), "w") as f:
        json.dump(res, f, indent=2, ensure_ascii=False)
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
