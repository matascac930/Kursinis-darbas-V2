#!/usr/bin/env python3
"""IoT Gateway surinkimo skriptas (collector): prenumeruoja MQTT temą ir išsaugo gautas
žinutes CSV faile. Veikia kaip systemd Type=notify tarnyba (READY=1, WATCHDOG=1), taip pat
po Supervisor ar Docker. Gyvavimo ciklo įvykiai spausdinami eilutėmis „IOTEVT ...“."""
import json, os, signal, socket, time

CFG = os.environ.get("IOT_CFG", "unknown")


def evt(kind, **kw):
    extra = "".join(f" {k}={v}" for k, v in kw.items())
    print(f"IOTEVT {kind} svc=collector cfg={CFG} pid={os.getpid()} "
          f"mono_us={time.monotonic_ns() // 1000}{extra}", flush=True)


evt("START")                      # procesas gyvas ir vykdo mūsų kodą
import paho.mqtt.client as mqtt  # noqa: E402

HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
PORT = int(os.environ.get("MQTT_PORT", "1883"))
TOPIC = os.environ.get("MQTT_TOPIC", "iot/sensor/#")
QOS = int(os.environ.get("MQTT_QOS", "0"))
DATA_DIR = os.environ.get("DATA_DIR", "/var/lib/iot-gateway")
stop = False
ready_n = 0
out = None


def notify(msg):
    """sd_notify be papildomų bibliotekų; ne systemd aplinkoje tyliai nieko nedaro."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return False
    if addr.startswith("@"):
        addr = "\0" + addr[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect(addr)
            s.sendall(msg.encode())
        return True
    except OSError:
        return False


def new_client(cid):
    try:
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid)
    except AttributeError:      # paho-mqtt 1.x
        return mqtt.Client(client_id=cid)


def conn_ok(rc):
    return (not rc.is_failure) if hasattr(rc, "is_failure") else rc == 0


def on_connect(client, userdata, flags, rc, *a):
    if conn_ok(rc):
        client.subscribe(TOPIC, qos=QOS)


def on_subscribe(client, userdata, mid, *a):
    global ready_n
    ready_n += 1
    evt("READY", n=ready_n)       # MQTT prenumerata aktyvi: funkcinis atsistatymas


def on_message(client, userdata, msg):
    try:
        d = json.loads(msg.payload)
        out.write(f"{d['sid']},{d['seq']},{d['ts_ns']},{time.time_ns()},"
                  f"{time.monotonic_ns() // 1000}\n")
    except (ValueError, KeyError, TypeError):
        pass


def handle_term(signum, frame):
    global stop
    stop = True


def main():
    global out
    signal.signal(signal.SIGTERM, handle_term)
    signal.signal(signal.SIGINT, handle_term)
    path = os.path.join(DATA_DIR, f"collector_{CFG}.csv")
    new_file = not os.path.exists(path) or os.path.getsize(path) == 0
    out = open(path, "a", buffering=1)
    if new_file:
        out.write("sid,seq,ts_ns,recv_real_ns,recv_mono_us\n")
    client = new_client(f"iot-collector-{os.getpid()}")
    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=0.2, max_delay=2)
    client.connect_async(HOST, PORT, keepalive=10)
    client.loop_start()
    notify("READY=1")             # systemd: tarnyba inicializuota
    wd_s = int(os.environ.get("WATCHDOG_USEC", "0")) / 1e6
    ping_every = wd_s / 2 if wd_s > 0 else None
    last_ping = 0.0
    while not stop:
        now = time.monotonic()
        if ping_every and now - last_ping >= ping_every:
            notify("WATCHDOG=1")  # gyvumo signalas; sustojus procesui jis nebesiunčiamas
            last_ping = now
        time.sleep(0.1)
    notify("STOPPING=1")
    client.loop_stop()
    client.disconnect()
    out.close()
    evt("STOP")


if __name__ == "__main__":
    main()
