#!/usr/bin/env python3
"""Jutiklio simuliatorius: kas SIM_INTERVAL s siunčia imitacinį matavimą į MQTT brokerį.
Kiekviena žinutė turi sekos numerį (seq) ir laiko žymę; išsiųsti įrašai saugomi sim_sent.csv."""
import json, math, os, random, signal, time

CFG = "sim"


def evt(kind, **kw):
    extra = "".join(f" {k}={v}" for k, v in kw.items())
    print(f"IOTEVT {kind} svc=simulator cfg={CFG} pid={os.getpid()} "
          f"mono_us={time.monotonic_ns() // 1000}{extra}", flush=True)


evt("START")
import paho.mqtt.client as mqtt  # noqa: E402

HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
PORT = int(os.environ.get("MQTT_PORT", "1883"))
QOS = int(os.environ.get("MQTT_QOS", "0"))
INTERVAL = float(os.environ.get("SIM_INTERVAL", "2.0"))
SENSOR = os.environ.get("SENSOR_ID", "s1")
DATA_DIR = os.environ.get("DATA_DIR", "/var/lib/iot-gateway")
SID = time.time_ns()          # simuliatoriaus paleidimo ID (seq numeriai galioja jo viduje)
TOPIC = f"iot/sensor/{SENSOR}"
stop = False


def new_client(cid):
    try:
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid)
    except AttributeError:      # paho-mqtt 1.x
        return mqtt.Client(client_id=cid)


def on_connect(client, userdata, flags, rc, *a):
    evt("LINK", state="up")


def on_disconnect(client, userdata, *a):
    evt("LINK", state="down")


def handle_term(signum, frame):
    global stop
    stop = True


def main():
    signal.signal(signal.SIGTERM, handle_term)
    signal.signal(signal.SIGINT, handle_term)
    path = os.path.join(DATA_DIR, "sim_sent.csv")
    new_file = not os.path.exists(path) or os.path.getsize(path) == 0
    sent = open(path, "a", buffering=1)
    if new_file:
        sent.write("sid,seq,real_ns,mono_us,rc\n")
    client = new_client(f"iot-sim-{os.getpid()}")
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.reconnect_delay_set(min_delay=0.2, max_delay=2)
    client.connect_async(HOST, PORT, keepalive=10)
    client.loop_start()
    seq = 0
    nxt = time.monotonic()
    while not stop:
        nxt += INTERVAL
        seq += 1
        real = time.time_ns()
        payload = {"sid": SID, "sensor": SENSOR, "seq": seq, "ts_ns": real,
                   "value": round(22 + 3 * math.sin(seq / 30) + random.gauss(0, 0.2), 3)}
        mono = time.monotonic_ns() // 1000
        rc = client.publish(TOPIC, json.dumps(payload), qos=QOS).rc
        sent.write(f"{SID},{seq},{real},{mono},{int(rc)}\n")
        delay = nxt - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        else:
            nxt = time.monotonic()
    client.loop_stop()
    client.disconnect()
    evt("STOP")


if __name__ == "__main__":
    main()
