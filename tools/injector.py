#!/usr/bin/env python3
"""Gedimų injektorius ir bandymų serijų vykdytojas (paleisti su sudo).

  series : kol bus N tinkamų bandymų nutraukia (SIGKILL) arba sustabdo (SIGSTOP) tarnybą;
           jei VM sustojo (užmigo kompiuteris), bandymą pažymi STALL ir kartoja (R1, R3, R4, R7, R8)
  burst  : greitai pakartotini SIGKILL, kol suveikia StartLimit riba (R2)
  idle   : be gedimų, tik išteklių stebėsena (R5)

Kiekvienas veiksmas įrašomas į journald eilute „IOTEVT KILL ...“ su CLOCK_MONOTONIC (mono_us)
ir CLOCK_REALTIME (real_ns) reikšmėmis, paimtomis TIESIOG PRIEŠ siunčiant signalą."""
import argparse, os, random, signal, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.environ.get("RESULTS_DIR", "/opt/iot-gateway/results")
SIGNALS = {"KILL": signal.SIGKILL, "STOP": signal.SIGSTOP}
STALL_MARGIN = 5.0     # s: tiek ilgiau už numatytą laukimą reiškia, kad VM buvo sustojusi


def emit(kind, **kw):
    msg = "IOTEVT " + kind + "".join(f" {k}={v}" for k, v in kw.items())
    subprocess.run(["logger", "-t", "iot-injector", msg], check=False)
    print(msg, flush=True)


def sh(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def get_pid(cfg, target):
    """Pagrindinio proceso PID pagal konfigūraciją; 0, jei proceso nėra."""
    if target == "broker":
        out = sh(["systemctl", "show", "-p", "MainPID", "--value", "mosquitto.service"])
    elif cfg.startswith("sysd"):
        out = sh(["systemctl", "show", "-p", "MainPID", "--value", "iot-collector.service"])
    elif cfg == "supervisor":
        out = sh(["supervisorctl", "pid", "collector"])
    elif cfg == "docker":
        out = sh(["docker", "inspect", "-f", "{{.State.Pid}}", "iot-collector"])
    else:
        out = ""
    try:
        return int(out)
    except ValueError:
        return 0


def wait_pid(cfg, target, timeout=20.0, different_from=0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        pid = get_pid(cfg, target)
        if pid > 0 and pid != different_from:
            return pid
        time.sleep(0.05)
    return 0


def inject(sig_name, pid):
    """Siunčia signalą ir grąžina (mono_us, real_ns), paimtus prieš signalą."""
    real = time.time_ns()
    mono = time.monotonic_ns() // 1000
    os.kill(pid, SIGNALS[sig_name])
    return mono, real


def start_res_logger(a):
    os.makedirs(RESULTS_DIR, exist_ok=True)
    path = os.path.join(RESULTS_DIR, f"res_{a.cfg}_{a.run}.csv")
    return subprocess.Popen([sys.executable, os.path.join(HERE, "resource_logger.py"),
                             "--out", path, "--cfg", a.cfg, "--interval", "1"])


def stop_res_logger(p):
    if p:
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()


def series(a):
    """Vykdo, kol bus a.n TINKAMŲ bandymų. Jei bandymo metu VM sustojo (pvz., užmigo
    kompiuteris), bandymas pažymimas STALL, neįskaitomas ir kartojamas."""
    rng = random.Random(a.seed)
    res = None if a.no_resources else start_res_logger(a)
    max_attempts = a.max_attempts or int(a.n * 1.5) + 3
    emit("SERIES_START", cfg=a.cfg, target=a.target, sig=a.signal, run=a.run, n=a.n)
    done = attempt = 0
    try:
        while done < a.n and attempt < max_attempts:
            attempt += 1
            i = attempt
            if wait_pid(a.cfg, a.target) == 0:
                emit("ABORT", cfg=a.cfg, run=a.run, i=i, reason="no_pid")
                break
            jit = rng.uniform(0, a.jitter)
            t_j = time.monotonic()
            time.sleep(jit)                           # atsitiktinė fazė 2 s siuntimo ciklo atžvilgiu
            if time.monotonic() - t_j > jit + STALL_MARGIN:
                emit("STALL", cfg=a.cfg, run=a.run, i=i, phase="pre", elapsed_s=round(time.monotonic() - t_j, 1))
                time.sleep(10)
                continue                              # nieko nenutraukta; kartojame
            pid = get_pid(a.cfg, a.target)
            if pid == 0:
                emit("ABORT", cfg=a.cfg, run=a.run, i=i, reason="no_pid")
                break
            mono, real = inject(a.signal, pid)
            emit("KILL", cfg=a.cfg, target=a.target, run=a.run, i=i, sig=a.signal, mode="series",
                 pid=pid, settle=a.settle, mono_us=mono, real_ns=real)
            t_k = time.monotonic()
            time.sleep(a.settle)
            elapsed = time.monotonic() - t_k
            stalled = elapsed > a.settle + STALL_MARGIN
            newpid = get_pid(a.cfg, a.target)
            ok = newpid > 0 and newpid != pid
            if not ok and a.signal == "STOP":         # tarnyba neatsistatė: išvalome ranka
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                time.sleep(3)
            emit("CHECK", cfg=a.cfg, target=a.target, run=a.run, i=i, sig=a.signal,
                 ok=int(ok), newpid=newpid, stalled=int(stalled))
            if stalled:
                emit("STALL", cfg=a.cfg, run=a.run, i=i, phase="post", elapsed_s=round(elapsed, 1))
                time.sleep(10)                        # leidžiame sistemai nusistovėti; bandymas nepriskaitomas
            else:
                done += 1
        if done < a.n:
            emit("INCOMPLETE", cfg=a.cfg, run=a.run, valid=done, wanted=a.n, attempts=attempt)
    finally:
        emit("SERIES_END", cfg=a.cfg, target=a.target, sig=a.signal, run=a.run, valid=done, attempts=attempt)
        stop_res_logger(res)


def burst(a):
    emit("BURST_START", cfg=a.cfg, run=a.run, kills=a.kills)
    last, done = 0, 0
    for i in range(1, a.kills + 1):
        pid = wait_pid(a.cfg, "collector", timeout=a.wait, different_from=last)
        if pid == 0:
            break
        mono, real = inject("KILL", pid)
        emit("KILL", cfg=a.cfg, target="collector", run=a.run, i=i, sig="KILL", mode="burst",
             pid=pid, settle=0, mono_us=mono, real_ns=real)
        last, done = pid, done + 1
    time.sleep(1.5)
    state = sh(["systemctl", "show", "-p", "ActiveState,SubState,Result", "iot-collector.service"])
    emit("BURST_RESULT", cfg=a.cfg, run=a.run, kills=done, state=state.replace("\n", ","))
    sh(["systemctl", "reset-failed", "iot-collector.service"])
    sh(["systemctl", "start", "iot-collector.service"])
    time.sleep(2)
    emit("RESET", cfg=a.cfg, run=a.run, active=sh(["systemctl", "is-active", "iot-collector.service"]))


def idle(a):
    res = start_res_logger(a)
    emit("IDLE_START", cfg=a.cfg, run=a.run, seconds=a.seconds)
    try:
        time.sleep(a.seconds)
    finally:
        emit("IDLE_END", cfg=a.cfg, run=a.run)
        stop_res_logger(res)


def main():
    if os.geteuid() != 0:
        sys.exit("Paleiskite su sudo (reikia siųsti signalus kito naudotojo procesams).")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("series")
    s.add_argument("--cfg", required=True)
    s.add_argument("--target", choices=["collector", "broker"], default="collector")
    s.add_argument("--signal", choices=list(SIGNALS), default="KILL")
    s.add_argument("-n", type=int, default=30)
    s.add_argument("--run", required=True, help="serijos ID, pvz. p1 (pilotinė), r1, r2")
    s.add_argument("--settle", type=float, default=15.0, help="laukimas po gedimo, s")
    s.add_argument("--jitter", type=float, default=2.0, help="atsitiktinė pauzė prieš gedimą, s")
    s.add_argument("--seed", type=int, default=42)
    s.add_argument("--max-attempts", type=int, default=0, help="didžiausias bandymų (su pakartojimais) skaičius")
    s.add_argument("--no-resources", action="store_true")
    s.set_defaults(fn=series)
    b = sub.add_parser("burst")
    b.add_argument("--cfg", required=True)
    b.add_argument("--run", required=True)
    b.add_argument("--kills", type=int, default=10)
    b.add_argument("--wait", type=float, default=5.0)
    b.set_defaults(fn=burst)
    d = sub.add_parser("idle")
    d.add_argument("--cfg", required=True)
    d.add_argument("--run", required=True)
    d.add_argument("--seconds", type=int, default=300)
    d.set_defaults(fn=idle)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
