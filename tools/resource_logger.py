#!/usr/bin/env python3
"""Išteklių stebėtojas (R5): kas --interval s įrašo cgroup v2 CPU/RAM skaitiklius pasirinktos
konfigūracijos tarnyboms ir viso mazgo CPU/RAM. Rašo ilgąjį CSV; skaičiavimus atlieka analyze.py."""
import argparse, glob, os, signal, time

CG_ROOT = "/sys/fs/cgroup"
GROUPS = {
    "sysd": ["system.slice/iot-collector.service"],
    "supervisor": ["system.slice/supervisor.service"],
    "docker": ["system.slice/docker.service", "system.slice/containerd.service",
               "system.slice/docker-*.scope"],
}
stop = False


def handle(signum, frame):
    global stop
    stop = True


def read_kv(path, key):
    try:
        with open(path) as f:
            for line in f:
                k, _, v = line.partition(" ")
                if k == key:
                    return int(v)
    except OSError:
        pass
    return ""


def read_int(path):
    try:
        with open(path) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return ""


def node_cpu():
    with open("/proc/stat") as f:
        v = [int(x) for x in f.readline().split()[1:]]
    total = sum(v[:8])
    idle = v[3] + (v[4] if len(v) > 4 else 0)       # idle + iowait
    return total - idle, total


def mem_available_kb():
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1])
    return ""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--cfg", required=True)
    p.add_argument("--interval", type=float, default=1.0)
    a = p.parse_args()
    signal.signal(signal.SIGTERM, handle)
    signal.signal(signal.SIGINT, handle)
    patterns = GROUPS["sysd" if a.cfg.startswith("sysd") else a.cfg]
    new_file = not os.path.exists(a.out) or os.path.getsize(a.out) == 0
    f = open(a.out, "a", buffering=1)
    if new_file:
        f.write("mono_us,real_ns,node_busy,node_total,mem_avail_kb,cg,cpu_usec,mem_cur,mem_anon\n")
    nxt = time.monotonic()
    while not stop:
        mono = time.monotonic_ns() // 1000
        real = time.time_ns()
        busy, total = node_cpu()
        avail = mem_available_kb()
        for pat in patterns:
            paths = sorted(glob.glob(os.path.join(CG_ROOT, pat))) or [None]
            for path in paths:
                if path is None:
                    name, cpu, cur, anon = pat, "", "", ""
                else:
                    name = os.path.relpath(path, CG_ROOT)
                    cpu = read_kv(os.path.join(path, "cpu.stat"), "usage_usec")
                    cur = read_int(os.path.join(path, "memory.current"))
                    anon = read_kv(os.path.join(path, "memory.stat"), "anon")
                f.write(f"{mono},{real},{busy},{total},{avail},{name},{cpu},{cur},{anon}\n")
        nxt += a.interval
        time.sleep(max(0.0, nxt - time.monotonic()))
    f.close()


if __name__ == "__main__":
    main()
