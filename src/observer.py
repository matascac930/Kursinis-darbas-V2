#!/usr/bin/env python3
"""Nepriklausomas MQTT stebėtojas (observer): prenumeruoja tą pačią temą kaip collector ir
saugo gautų žinučių sekos numerius (observer.csv). Naudojamas prarastoms žinutėms vertinti (R7).
Gedimų injektorius šios tarnybos niekada nenutraukia."""
import json, os, signal, time


def evt(kind, **kw):
    extra = "".join(f" {k}={v}" for k, v in kw.items())
    print(f"IOTEVT {kind} svc=observer cfg=obs pid={os.getpid()} "
          f"mono_us={time.monotonic_ns() // 1000}{extra}", flush=True)


evt("START")
import paho.mqtt.client as mqtt  # noqa: E402

HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
PORT = int(os.environ.get("MQTT_PORT", "1883"))
TOPIC = os.environ.get("MQTT_TOPIC", "iot/sensor/#")
QOS = int(os.environ.get("MQTT_QOS", "0"))
DATA_DIR = os.environ.get("DATA_DIR", "/var/lib/iot-gateway")
stop = False
ready_n = 0
out = None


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
    evt("READY", n=ready_n)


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
    path = os.path.join(DATA_DIR, "observer.csv")
    new_file = not os.path.exists(path) or os.path.getsize(path) == 0
    out = open(path, "a", buffering=1)
    if new_file:
        out.write("sid,seq,ts_ns,recv_real_ns,recv_mono_us\n")
    client = new_client(f"iot-observer-{os.getpid()}")
    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=0.2, max_delay=2)
    client.connect_async(HOST, PORT, keepalive=10)
    client.loop_start()
    while not stop:
        time.sleep(0.2)
    client.loop_stop()
    client.disconnect()
    out.close()
    evt("STOP")


if __name__ == "__main__":
    main()
