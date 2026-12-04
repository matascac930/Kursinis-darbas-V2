#!/usr/bin/env python3
"""Bazinė serija be gedimų (R9): kiek žinučių išsiųsta, kiek išsaugojo collector ir observer,
ar nėra sekos pralaidų, kokie intervalai tarp žinučių.
Naudojimas: python3 check_baseline.py --cfg sysd-100ms --seconds 600"""
import argparse, csv, json, os, statistics, time

DATA_DIR = os.environ.get("DATA_DIR", "/var/lib/iot-gateway")
RESULTS_DIR = os.environ.get("RESULTS_DIR", "/opt/iot-gateway/results")


def rows(name):
    with open(os.path.join(DATA_DIR, name), newline="") as f:
        return list(csv.DictReader(f))


def interval_stats(ts_us, nominal_s):
    d = [(b - a) / 1e6 for a, b in zip(ts_us, ts_us[1:])]
    if len(d) < 2:
        return {}
    return {"n": len(d), "mean_s": round(statistics.fmean(d), 4),
            "std_s": round(statistics.stdev(d), 4),
            "max_abs_dev_s": round(max(abs(x - nominal_s) for x in d), 4)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cfg", required=True)
    p.add_argument("--seconds", type=int, default=600, help="vertinamo lango trukmė")
    p.add_argument("--interval", type=float, default=2.0)
    a = p.parse_args()
    now = time.time_ns()
    hi = now - 3_000_000_000                       # paskutinės 3 s dar gali būti kelyje
    lo = hi - a.seconds * 1_000_000_000
    sim = [r for r in rows("sim_sent.csv") if lo <= int(r["real_ns"]) <= hi]
    if not sim:
        raise SystemExit("sim_sent.csv lange nėra įrašų: ar veikia iot-simulator?")
    sid = sim[-1]["sid"]
    sim = [r for r in sim if r["sid"] == sid]
    sent = {int(r["seq"]) for r in sim}
    res = {"cfg": a.cfg, "window_s": a.seconds, "sent": len(sent),
           "sim_interval": interval_stats([int(r["mono_us"]) for r in sim], a.interval)}
    for name, key in ((f"collector_{a.cfg}.csv", "collector"), ("observer.csv", "observer")):
        got = [r for r in rows(name) if r["sid"] == sid and int(r["seq"]) in sent]
        seqs = sorted({int(r["seq"]) for r in got})
        missing = sorted(sent - set(seqs))
        res[key] = {"stored": len(seqs), "pct": round(100.0 * len(seqs) / len(sent), 2),
                    "missing_count": len(missing), "missing_first": missing[:10],
                    "duplicates": len(got) - len(seqs),
                    "arrival_interval": interval_stats(
                        [int(r["recv_mono_us"]) for r in got], a.interval)}
    os.makedirs(RESULTS_DIR, exist_ok=True)
    out = os.path.join(RESULTS_DIR, f"baseline_{a.cfg}.json")
    with open(out, "w") as f:
        json.dump(res, f, indent=2)
    print(json.dumps(res, indent=2))
    print(f"\nĮrašyta: {out}")


if __name__ == "__main__":
    main()
