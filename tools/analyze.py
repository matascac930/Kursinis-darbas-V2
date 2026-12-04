#!/usr/bin/env python3
"""Rezultatų analizė (R4, R5, R7, R10, R14).

  analyze.py recovery  [--journal F] [--tmax-ms X] [--wd-bound-ms Y]
                       aptikimo/atstatymo laikai iš journald (Y = WatchdogSec+RestartSec+paklaida, R3)
  analyze.py suggest [--run p1] [--watchdog-ms 2000]  iš piloto: Tmax, N, R3 paklaida ir riba
  analyze.py resources                              CPU/RAM sąnaudos (steady / recovery)
  analyze.py plot [--run r1]                        grafikai (reikia python3-matplotlib)

Laikai skaičiuojami iš CLOCK_MONOTONIC žymių: injektoriaus KILL įvykio, tarnybos START/READY
įvykių ir systemd / Supervisor / Docker žurnalo eilučių. Visi pjūviai: sudo ./analyze.py ..."""
import argparse, bisect, csv, glob, json, math, os, re, statistics, subprocess, sys
from collections import defaultdict

RESULTS_DIR = os.environ.get("RESULTS_DIR", "/opt/iot-gateway/results")
DATA_DIR = os.environ.get("DATA_DIR", "/var/lib/iot-gateway")

# --- Žurnalo eilučių šablonai. Jei jūsų versijoje formuluotė kita, keiskite TIK čia. ---
RE_EVT = re.compile(r"IOTEVT (\w+)(.*)")
RE_KV = re.compile(r"(\w+)=(\S*)")
RE_DOCKER = re.compile(r"IOTEVT DOCKER (\w+) real_ns=(\d+)")
RE_SYSD_EXIT = re.compile(r"^(\S+\.service): Main process exited")
RE_SYSD_WD = re.compile(r"^(\S+\.service): Watchdog timeout")
RE_SYSD_STARTED = re.compile(r"^Started (\S+\.service)")
RE_SYSD_LIMIT = re.compile(r"^(\S+\.service): .*(start-limit-hit|repeated too quickly)")
RE_SUP_EXIT = re.compile(r"exited: collector \(")
RELEVANT = re.compile(r"IOTEVT|Main process exited|Watchdog timeout|^Started |"
                      r"start-limit-hit|repeated too quickly|exited: collector")


def msg_text(d):
    m = d.get("MESSAGE")
    if isinstance(m, list):
        try:
            return bytes(m).decode("utf-8", "replace")
        except (TypeError, ValueError):
            return ""
    return m or ""


def read_journal_lines(path):
    if path:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    p = subprocess.run(["journalctl", "-o", "json", "--no-pager", "--output-fields=MESSAGE"],
                       capture_output=True, text=True, check=True)
    return p.stdout.splitlines()


def classify(msg):
    m = RE_DOCKER.search(msg)
    if m:
        return "DOCKER_" + m.group(1).upper(), {"real_ns": m.group(2)}
    m = RE_EVT.search(msg)
    if m:
        return m.group(1), dict(RE_KV.findall(m.group(2)))
    for rx, kind in ((RE_SYSD_EXIT, "SYSD_EXIT"), (RE_SYSD_WD, "SYSD_WD"),
                     (RE_SYSD_STARTED, "SYSD_STARTED"), (RE_SYSD_LIMIT, "SYSD_LIMIT")):
        m = rx.search(msg)
        if m:
            return kind, {"unit": m.group(1)}
    if RE_SUP_EXIT.search(msg):
        return "SUP_EXIT", {}
    return None, None


def load_events(journal_path):
    """{boot_id: [(t_us, kind, kv), ...]}, surikiuota pagal laiką."""
    boots, keep = defaultdict(list), []
    for line in read_journal_lines(journal_path):
        try:
            d = json.loads(line)
            msg = msg_text(d)
        except ValueError:
            continue
        if not RELEVANT.search(msg):
            continue
        keep.append(line)
        kind, kv = classify(msg)
        if kind is None:
            continue
        t = int(d["__MONOTONIC_TIMESTAMP"])
        if "mono_us" in kv:
            t = int(kv["mono_us"])
        boots[d.get("_BOOT_ID", "?")].append((t, kind, kv))
    if not journal_path:                       # išsaugome pjūvį pakartotinei analizei (R10)
        os.makedirs(RESULTS_DIR, exist_ok=True)
        with open(os.path.join(RESULTS_DIR, "journal_export.jsonl"), "w", encoding="utf-8") as f:
            f.write("\n".join(keep) + "\n")
    for evs in boots.values():
        evs.sort(key=lambda e: e[0])
    return boots


def read_csv_rows(path):
    try:
        with open(path, newline="") as f:
            return list(csv.DictReader(f))
    except OSError:
        return None


class DataStore:
    """sim_sent / collector / observer CSV failai prarastoms žinutėms (R7)."""

    def __init__(self, data_dir):
        self.dir, self.cache = data_dir, {}
        rows = read_csv_rows(os.path.join(data_dir, "sim_sent.csv")) or []
        self.sim = sorted((int(r["real_ns"]), r["sid"], r["seq"]) for r in rows)
        self.sim_t = [x[0] for x in self.sim]
        self.stalls = []                 # (pradžia_ns, pabaiga_ns): simuliatorius tylėjo > 5 s
        prev = None
        for r in sorted(rows, key=lambda r: int(r["real_ns"])):
            cur = (int(r["real_ns"]), int(r["mono_us"]))
            if prev and r["sid"] == prev[2] and (cur[0] - prev[0] > 5e9
                                               or 0 < cur[1] - prev[1] > 5e6):
                self.stalls.append((prev[0], cur[0]))
            prev = cur + (r["sid"],)

    def stalled(self, real0_ns, settle_s):
        """True, jei bandymo lange VM buvo sustojusi (pvz., užmigo kompiuteris)."""
        end = real0_ns + int(settle_s * 1e9)
        return any(a <= end and b >= real0_ns for a, b in self.stalls)

    def keys(self, name):
        if name not in self.cache:
            rows = read_csv_rows(os.path.join(self.dir, name))
            self.cache[name] = None if rows is None else {(r["sid"], r["seq"]) for r in rows}
        return self.cache[name]

    def lost(self, cfg, real0_ns, settle_s):
        lo, hi = real0_ns, real0_ns + int((settle_s - 1) * 1e9)
        i, j = bisect.bisect_left(self.sim_t, lo), bisect.bisect_right(self.sim_t, hi)
        sent = {(sid, seq) for _, sid, seq in self.sim[i:j]}
        out = []
        for name in (f"collector_{cfg}.csv", "observer.csv"):
            k = self.keys(name)
            out.append("" if k is None or not sent else len(sent - k))
        return out


def find_detect(win, kv, t0):
    cfg, target, sig = kv["cfg"], kv["target"], kv["sig"]
    if target == "broker" or cfg.startswith("sysd"):
        unit = "mosquitto.service" if target == "broker" else "iot-collector.service"
        want = "SYSD_WD" if (sig == "STOP" and target == "collector") else "SYSD_EXIT"
        for t, k, d in win:
            if k == want and d.get("unit") == unit:
                return t
    elif cfg == "supervisor":
        for t, k, d in win:
            if k == "SUP_EXIT":
                return t
    elif cfg == "docker":
        for t, k, d in win:
            if k == "DOCKER_DIE" and int(d["real_ns"]) >= int(kv["real_ns"]):
                return t0 + (int(d["real_ns"]) - int(kv["real_ns"])) // 1000
    return None


def find_start(win, kv):
    if kv["target"] == "broker":
        for t, k, d in win:
            if k == "SYSD_STARTED" and d.get("unit") == "mosquitto.service":
                return t, None
        return None, None
    for t, k, d in win:
        if k == "START" and d.get("svc") == "collector" and d.get("cfg") == kv["cfg"] \
                and d.get("pid") != kv["pid"]:
            return t, d.get("pid")
    return None, None


def find_ready(win, kv, new_pid):
    svc = "observer" if kv["target"] == "broker" else "collector"
    for t, k, d in win:
        if k == "READY" and d.get("svc") == svc and (svc == "observer" or d.get("pid") == new_pid):
            return t
    return None


def ms(a, b):
    return "" if a is None or b is None else round((a - b) / 1000.0, 3)


def analyze_kills(boots, store):
    rows, bursts = [], []
    for boot, evs in boots.items():
        times = [e[0] for e in evs]
        checks = {(d.get("cfg"), d.get("target"), d.get("run"), d.get("i"), d.get("sig")): d
                  for t, k, d in evs if k == "CHECK"}
        for t0, kind, kv in evs:
            if kind != "KILL":
                continue
            settle = float(kv.get("settle", 15))
            if kv.get("mode") == "burst":
                bursts.append((boot, t0, kv))
                continue
            win = evs[bisect.bisect_left(times, t0):bisect.bisect_right(times, t0 + settle * 1e6)]
            t_det = find_detect(win, kv, t0)
            t_start, new_pid = find_start(win, kv)
            t_ready = find_ready(win, kv, new_pid)
            chk = checks.get((kv["cfg"], kv["target"], kv["run"], kv["i"], kv["sig"]))
            ok = int(t_start is not None and (chk is None or chk.get("ok") == "1"))
            lc, lo = store.lost(kv["cfg"], int(kv["real_ns"]), settle)
            rows.append({"run": kv["run"], "cfg": kv["cfg"], "target": kv["target"],
                         "sig": kv["sig"], "i": int(kv["i"]), "boot": boot[:8],
                         "t_kill_us": t0, "ok": ok, "detect_ms": ms(t_det, t0),
                         "restart_ms": ms(t_start, t_det), "total_ms": ms(t_start, t0),
                         "func_ms": ms(t_ready, t0), "lost_collector": lc, "lost_observer": lo,
                         "vm_stall": int(store.stalled(
                             int(kv["real_ns"]),
                             (t_start - t0) / 1e6 if t_start is not None else settle)
                             or (chk is not None and chk.get("stalled") == "1"))})
    rows.sort(key=lambda r: (r["run"], r["cfg"], r["target"], r["sig"], r["i"]))
    return rows, bursts


def stats(xs):
    xs = sorted(x for x in xs if x != "")
    if not xs:
        return {}
    n = len(xs)
    return {"n": n, "mean": statistics.fmean(xs), "median": statistics.median(xs),
            "std": statistics.stdev(xs) if n > 1 else 0.0, "min": xs[0], "max": xs[-1],
            "p95": xs[min(n - 1, math.ceil(0.95 * n) - 1)]}


def summarize(rows, tmax_ms, wd_bound_ms=0):
    groups = defaultdict(list)
    for r in rows:
        groups[(r["run"], r["cfg"], r["target"], r["sig"])].append(r)
    out = []
    for (run, cfg, target, sig), rs in sorted(groups.items()):
        valid = [r for r in rs if not r["vm_stall"]]
        s = {"run": run, "cfg": cfg, "target": target, "sig": sig, "n": len(rs),
             "n_stall": len(rs) - len(valid), "n_valid": len(valid),
             "n_ok": sum(r["ok"] for r in valid)}
        s["ok_pct"] = round(100.0 * s["n_ok"] / s["n_valid"], 1) if valid else ""
        good = [r for r in valid if r["ok"]]
        for m in ("detect_ms", "restart_ms", "total_ms", "func_ms"):
            for k, v in stats([r[m] for r in good]).items():
                s[f"{m}_{k}"] = round(v, 3) if k != "n" else v
        for m in ("lost_collector", "lost_observer"):
            st = stats([r[m] for r in valid])
            s[f"{m}_mean"] = round(st["mean"], 2) if st else ""
            s[f"{m}_max"] = st.get("max", "")
        tot = [r["total_ms"] for r in good if r["total_ms"] != ""]
        bound = wd_bound_ms if sig == "STOP" else tmax_ms
        if bound and tot:
            s["bound_ms"] = bound
            s["within_bound_pct"] = round(100.0 * sum(x <= bound for x in tot) / len(tot), 1)
        st = stats(tot)
        if st and st["mean"] > 0 and st["n"] > 1:
            s["n_for_10pct"] = math.ceil((1.96 * st["std"] / (0.1 * st["mean"])) ** 2)
        out.append(s)
    return out


def fmt(s, m):
    if f"{m}_mean" not in s:
        return "–"
    return "{:.1f} / {:.1f} / {:.1f} / {:.1f}".format(
        s[f"{m}_mean"], s[f"{m}_median"], s[f"{m}_std"], s[f"{m}_max"])


def write_outputs(rows, summ, bursts, evs_by_boot):
    os.makedirs(RESULTS_DIR, exist_ok=True)
    if rows:
        with open(os.path.join(RESULTS_DIR, "recovery_runs.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    if summ:
        cols = []
        for s in summ:
            cols += [c for c in s if c not in cols]
        with open(os.path.join(RESULTS_DIR, "recovery_summary.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(summ)
    md = ["# Atsistatymo laikų suvestinė", "",
          "Formatas: vidurkis / mediana / std. nuokrypis / maksimumas, ms. "
          "Atstatymas = START − aptikimas; Iš viso = START − SIGKILL/SIGSTOP; "
          "Funkcinis = MQTT prenumerata atkurta. Bandymai, kuriuose tarp gedimo ir naujo proceso "
          "starto VM buvo sustojusi (simuliatorius tylėjo > 5 s, pvz., užmigo kompiuteris), į "
          "statistiką neįtraukiami.", "",
          "| Serija | Konfig. | Tikslas | Sig. | N (visi / VM sustojo) | Sėkmė % (be sustojimų) | Aptikimas | Atstatymas | "
          "Iš viso | Funkcinis (vid.) | Prarastos (collector, vid./maks.) | N 10 % | ≤ riba, % |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in summ:
        md.append("| {run} | {cfg} | {target} | {sig} | {n} / {n_stall} | {ok_pct} | {a} | {b} | {c} | {d} | "
                  "{e} | {f} | {g} |".format(
                      a=fmt(s, "detect_ms"), b=fmt(s, "restart_ms"), c=fmt(s, "total_ms"),
                      d=s.get("func_ms_mean", "–"),
                      e=(f"{s['lost_collector_mean']} / {s['lost_collector_max']}"
                         if s.get("lost_collector_mean", "") != "" else "–"),
                      f=s.get("n_for_10pct", "–"), g=s.get("within_bound_pct", "–"), **s))
    if bursts:
        md += ["", "## R2: lūžių ciklo riba (burst)", ""]
        by_run = defaultdict(list)
        for boot, t, kv in bursts:
            by_run[(boot, kv["run"], kv["cfg"])].append(t)
        for (boot, run, cfg), ts in by_run.items():
            evs = evs_by_boot[boot]
            lim = [t for t, k, d in evs if k == "SYSD_LIMIT" and min(ts) <= t <= max(ts) + 8e6]
            idx = sum(1 for t in ts if lim and t <= lim[0])
            res = [d for t, k, d in evs if k == "BURST_RESULT" and d.get("run") == run]
            rst = [d for t, k, d in evs if k == "RESET" and d.get("run") == run]
            md.append(f"- serija {run}, {cfg}: nutraukimų {len(ts)}; start-limit pranešimas žurnale („repeated too quickly“ / start-limit-hit): "
                      f"{'TAIP' if lim else 'NE'}; riba pasiekta po {idx} nutraukimo; "
                      f"būsena: {res[0].get('state') if res else '–'}; "
                      f"po reset-failed: {rst[0].get('active') if rst else '–'}")
    with open(os.path.join(RESULTS_DIR, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    return "\n".join(md)


def cmd_recovery(a):
    boots = load_events(a.journal)
    rows, bursts = analyze_kills(boots, DataStore(DATA_DIR))
    summ = summarize(rows, a.tmax_ms, a.wd_bound_ms)
    print(write_outputs(rows, summ, bursts, boots))
    print(f"\nĮrašyta: {RESULTS_DIR}/recovery_runs.csv, recovery_summary.csv, summary.md")


def cmd_suggest(a):
    """Pilotas -> parametrai pagrindinėms serijoms (Tmax, N, R3 paklaida ir riba)."""
    summ = read_csv_rows(os.path.join(RESULTS_DIR, "recovery_summary.csv")) or []
    runs = read_csv_rows(os.path.join(RESULTS_DIR, "recovery_runs.csv")) or []
    kill = [r for r in summ if r["run"] == a.run and r["sig"] == "KILL" and r["target"] == "collector"
            and r.get("total_ms_max")]
    if not kill:
        sys.exit(f"Serijoje {a.run} nėra SIGKILL rezultatų: pirma paleiskite analyze.py recovery")
    max_total = max(float(r["total_ms_max"]) for r in kill)
    tmax = math.ceil(1.5 * max_total / 500.0) * 500
    n10 = max([int(r["n_for_10pct"]) for r in kill if r.get("n_for_10pct")] or [0])
    n = max(30, n10)
    restart = [float(r["restart_ms"]) for r in runs if r["run"] == a.run and r["cfg"] == "sysd-100ms"
               and r["target"] == "collector" and r["sig"] == "KILL" and r["ok"] == "1"
               and r["vm_stall"] == "0" and r["restart_ms"] != ""]
    out = [f"Pilotas {a.run}: SIGKILL konfigūracijų: {len(kill)}; didžiausias iš viso = {max_total:.1f} ms",
           f"Tmax (R4)  = 1,5 x {max_total:.1f} ms, apvalinta iki 0,5 s  ->  {tmax:.0f} ms",
           f"N (R4, R8) = max(30; didžiausias „N 10 %“ = {n10})  ->  {n}"]
    if restart:
        p95 = stats(restart)["p95"]
        over = p95 - 100.0                     # sysd-100ms: RestartSec = 100 ms
        tol = math.ceil((over + 1.0) / 50.0) * 50
        bound = a.watchdog_ms + 100 + tol
        out += [f"Proceso paleidimo laikas (restart − RestartSec), p95 = {over:.0f} ms",
                f"R3 paklaida = p95 + 1 ms (matavimo paklaida), apvalinta iki 50 ms  ->  {tol:.0f} ms",
                f"R3 riba = WatchdogSec {a.watchdog_ms:.0f} + RestartSec 100 + paklaida {tol:.0f}  ->  {bound:.0f} ms",
                "",
                f"Pagrindinei analizei: analyze.py recovery --tmax-ms {tmax:.0f} --wd-bound-ms {bound:.0f}"]
    text = "\n".join(out)
    print(text)
    with open(os.path.join(RESULTS_DIR, "suggest.txt"), "w", encoding="utf-8") as f:
        f.write(text + "\n")


def cmd_resources(a):
    kills = defaultdict(list)
    for r in read_csv_rows(os.path.join(RESULTS_DIR, "recovery_runs.csv")) or []:
        kills[(r["cfg"], r["run"])].append(int(r["t_kill_us"]))
    out = []
    for path in sorted(glob.glob(os.path.join(RESULTS_DIR, "res_*.csv"))):
        cfg, run = os.path.basename(path)[4:-4].rsplit("_", 1)
        ticks, node = defaultdict(dict), {}
        for r in read_csv_rows(path) or []:
            t = int(r["mono_us"])
            node[t] = (int(r["node_busy"]), int(r["node_total"]), int(r["mem_avail_kb"]))
            ticks[t][r["cg"]] = (r["cpu_usec"], r["mem_cur"], r["mem_anon"])
        ks, prev, acc = kills.get((cfg, run), []), None, defaultdict(list)
        for t in sorted(ticks):
            if prev is not None and 0.5e6 <= t - prev <= 3e6:
                cpu = mem = anon = 0
                for cg, (c, m, an) in ticks[t].items():
                    if c != "":
                        pc = ticks[prev].get(cg, ("",))[0]
                        cpu += int(c) - int(pc) if pc != "" and int(pc) <= int(c) else int(c)
                    mem += int(m) if m != "" else 0
                    anon += int(an) if an != "" else 0
                nt = node[t][1] - node[prev][1]
                near = any(0 <= t - k <= 3e6 for k in ks)
                far = all(abs(t - k) > 6e6 for k in ks)
                phase = "recovery" if near else ("steady" if far else None)
                if phase:
                    acc[phase].append((100.0 * cpu / (t - prev), mem / 2**20, anon / 2**20,
                                       100.0 * (node[t][0] - node[prev][0]) / nt if nt else 0,
                                       node[t][2] / 1024))
            prev = t
        for phase, v in acc.items():
            col = list(zip(*v))
            out.append({"cfg": cfg, "run": run, "phase": phase, "ticks": len(v),
                        "svc_cpu_pct_mean": round(statistics.fmean(col[0]), 3),
                        "svc_cpu_pct_max": round(max(col[0]), 3),
                        "svc_mem_mib_mean": round(statistics.fmean(col[1]), 2),
                        "svc_anon_mib_mean": round(statistics.fmean(col[2]), 2),
                        "node_cpu_pct_mean": round(statistics.fmean(col[3]), 3),
                        "node_mem_avail_mib_mean": round(statistics.fmean(col[4]), 1)})
    if not out:
        sys.exit("Nerasta res_*.csv failų arba nėra pakankamai ėminių.")
    with open(os.path.join(RESULTS_DIR, "resources_summary.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    print("| Konfig. | Serija | Fazė | Ėminių | Tarnybų CPU % | Tarnybų RAM MiB | "
          "Mazgo CPU % | Mazgo laisva RAM MiB |\n|---|---|---|---|---|---|---|---|")
    for r in out:
        print(f"| {r['cfg']} | {r['run']} | {r['phase']} | {r['ticks']} | {r['svc_cpu_pct_mean']} | "
              f"{r['svc_mem_mib_mean']} | {r['node_cpu_pct_mean']} | {r['node_mem_avail_mib_mean']} |")
    print(f"\nĮrašyta: {RESULTS_DIR}/resources_summary.csv")


def cmd_plot(a):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        sys.exit("Reikia: sudo apt install python3-matplotlib (arba braižykite kitame kompiuteryje)")
    rows = [r for r in read_csv_rows(os.path.join(RESULTS_DIR, "recovery_runs.csv")) or []
            if r["run"] == a.run and r["target"] == "collector" and r["sig"] == "KILL"
            and r["ok"] == "1" and r["total_ms"] != "" and r.get("vm_stall", "0") != "1"]
    figdir = os.path.join(RESULTS_DIR, "figures")
    os.makedirs(figdir, exist_ok=True)
    by = defaultdict(list)
    for r in rows:
        by[r["cfg"]].append(r)
    if by:
        names = sorted(by)
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.boxplot([[float(r["total_ms"]) for r in by[c]] for c in names])
        ax.set_xticklabels([f"{c}\n(N={len(by[c])})" for c in names])
        ax.set_ylabel("Atsistatymo laikas (SIGKILL → naujas procesas), ms")
        ax.set_title(f"Atsistatymo laiko pasiskirstymas, serija {a.run}")
        ax.grid(axis="y", alpha=0.3)
        fig.tight_layout()
        fig.savefig(os.path.join(figdir, f"fig_recovery_box_{a.run}.png"), dpi=150)
        fig, ax = plt.subplots(figsize=(7, 4))
        for c in names:
            ax.hist([float(r["total_ms"]) for r in by[c]], bins=15, alpha=0.5,
                    label=f"{c} (N={len(by[c])})")
        ax.set_xlabel("Atsistatymo laikas, ms")
        ax.set_ylabel("Bandymų skaičius")
        ax.legend()
        fig.tight_layout()
        fig.savefig(os.path.join(figdir, f"fig_recovery_hist_{a.run}.png"), dpi=150)
        fig, ax = plt.subplots(figsize=(7, 4))
        det = [statistics.fmean(float(r["detect_ms"]) for r in by[c] if r["detect_ms"] != "")
               if any(r["detect_ms"] != "" for r in by[c]) else 0 for c in names]
        rst = [statistics.fmean(float(r["restart_ms"]) for r in by[c] if r["restart_ms"] != "")
               if any(r["restart_ms"] != "" for r in by[c]) else 0 for c in names]
        labs = [f"{c}\n(N={len(by[c])})" for c in names]
        ax.bar(labs, det, label="Aptikimas")
        ax.bar(labs, rst, bottom=det, label="Atstatymas")
        ax.set_xlabel("Konfigūracija")
        ax.set_ylabel("Vidutinis laikas, ms")
        ax.legend()
        fig.tight_layout()
        fig.savefig(os.path.join(figdir, f"fig_detect_restart_{a.run}.png"), dpi=150)
    res = read_csv_rows(os.path.join(RESULTS_DIR, "resources_summary.csv")) or []
    res = [r for r in res if r["run"] == a.run]
    if res:
        cfgs = sorted({r["cfg"] for r in res})

        def tk(c, ph):
            return next((r["ticks"] for r in res if r["cfg"] == c and r["phase"] == ph), "0")
        fig, axs = plt.subplots(1, 2, figsize=(9, 4))
        for ax, key, lab in ((axs[0], "svc_cpu_pct_mean", "Tarnybų CPU, % vieno branduolio"),
                             (axs[1], "svc_mem_mib_mean", "Tarnybų RAM, MiB")):
            for off, ph in ((-0.2, "steady"), (0.2, "recovery")):
                ax.bar([i + off for i, c in enumerate(cfgs)],
                       [float(next((r[key] for r in res if r["cfg"] == c and r["phase"] == ph), 0))
                        for c in cfgs], width=0.4, label=ph)
            ax.set_xticks(range(len(cfgs)))
            ax.set_xticklabels([f"{c}\n(N={tk(c, 'steady')}/{tk(c, 'recovery')})"
                                for c in cfgs], fontsize=7)
            ax.set_xlabel("Konfigūracija (N = ėminių sk. steady/recovery)")
            ax.set_ylabel(lab)
            ax.legend()
        fig.tight_layout()
        fig.savefig(os.path.join(figdir, f"fig_resources_{a.run}.png"), dpi=150)
    print(f"Grafikai: {figdir}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("recovery")
    r.add_argument("--journal", help="naudoti išsaugotą journal_export.jsonl")
    r.add_argument("--tmax-ms", type=float, default=0, help="atsistatymo riba Tmax, ms (SIGKILL)")
    r.add_argument("--wd-bound-ms", type=float, default=0,
                   help="R3 riba: WatchdogSec + RestartSec + paklaida, ms (SIGSTOP)")
    r.set_defaults(fn=cmd_recovery)
    g0 = sub.add_parser("suggest")
    g0.add_argument("--run", default="p1")
    g0.add_argument("--watchdog-ms", type=float, default=2000)
    g0.set_defaults(fn=cmd_suggest)
    sub.add_parser("resources").set_defaults(fn=cmd_resources)
    g = sub.add_parser("plot")
    g.add_argument("--run", default="r1")
    g.set_defaults(fn=cmd_plot)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
