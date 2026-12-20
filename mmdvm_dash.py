import asyncio
import json
import re
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List

import paho.mqtt.client as mqtt
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, StreamingResponse

MQTT_HOST = "127.0.0.1"
MQTT_PORT = 1883
HTTP_HOST = "0.0.0.0"
HTTP_PORT = 8080

BASE_DIR = Path(__file__).resolve().parent
app = FastAPI()

state: Dict[str, Any] = {
    "services": {},
    "active_tx": None,
    "last_heard": deque(maxlen=40),
    "raw_logs": deque(maxlen=30),
}

subscribers: List[asyncio.Queue] = []
loop: asyncio.AbstractEventLoop = None

RE_DMR_START = re.compile(
    r"DMR Slot (\d), received (?:RF|network) (?:voice )?header from ([A-Z0-9/-]+) to (?:TG )?([A-Z0-9/-]+)",
    re.I,
)
RE_DMR_END = re.compile(
    r"DMR Slot (\d), received (?:RF|network) end of voice transmission from ([A-Z0-9/-]+) to (?:TG )?([A-Z0-9/-]+), ([\d.]+) seconds(?:, (\d+)% packet loss)?(?:, BER: ([\d.]+)%)?(?:, RSSI: ([-\d/]+ dBm))?",
    re.I,
)
# Разрешаем пробелы в цели YSF (например, "DG-ID 0" или имена комнат)
RE_YSF_START = re.compile(
    r"YSF, received (?:RF|network) data from ([A-Z0-9/-]+)\s+to\s+(.+)$",
    re.I,
)
RE_YSF_END = re.compile(
    r"YSF, received (?:RF|network) end of transmission from ([A-Z0-9/-]+)\s+to\s+(.+?),\s*([\d.]+) seconds(?:, (\d+)% packet loss)?(?:, BER: ([\d.]+)%)?(?:, RSSI: ([-\d/]+ dBm))?",
    re.I,
)
RE_DSTAR_START = re.compile(
    r"D-Star, received (?:RF|network) header from ([A-Z0-9/ -]+?)\s+to\s+([A-Z0-9/ -]+)",
    re.I,
)
RE_DSTAR_END = re.compile(
    r"D-Star, received (?:RF|network) end of transmission from ([A-Z0-9/ -]+?)\s+to\s+([A-Z0-9/ -]+?),\s*([\d.]+) seconds(?:, (\d+)% packet loss)?(?:, BER: ([\d.]+)%)?(?:, RSSI: ([-\d/]+ dBm))?",
    re.I,
)
RE_NXDN_START = re.compile(
    r"NXDN,\s*(?:received\s+)?(?:RF|network)\s+(?:voice\s+)?(?:header|transmission|data)\s+from\s+([A-Z0-9/-]+)\s+to\s+(?:TG\s+)?([A-Z0-9/-]+)",
    re.I,
)
RE_NXDN_END = re.compile(
    r"NXDN,\s*(?:received\s+)?(?:RF|network)\s+end\s+of\s+(?:voice\s+)?transmission\s+from\s+([A-Z0-9/-]+)\s+to\s+(?:TG\s+)?([A-Z0-9/-]+),\s*([\d.]+)\s*seconds(?:,\s*(\d+)%\s*packet\s*loss)?(?:,\s*BER:\s*([\d.]+)%)?(?:,\s*RSSI:\s*([-\d/]+)\s*dBm)?",
    re.I,
)
RE_P25_START = re.compile(
    r"P25,\s*(?:received\s+)?(?:RF|network)\s+(?:voice\s+)?(?:header|transmission|data)\s+from\s+([A-Z0-9/-]+)\s+to\s+(?:TG\s+)?([A-Z0-9/-]+)",
    re.I,
)
RE_P25_END = re.compile(
    r"P25,\s*(?:received\s+)?(?:RF|network)\s+end\s+of\s+(?:voice\s+)?transmission\s+from\s+([A-Z0-9/-]+)\s+to\s+(?:TG\s+)?([A-Z0-9/-]+),\s*([\d.]+)\s*seconds(?:,\s*(\d+)%\s*packet\s*loss)?(?:,\s*BER:\s*([\d.]+)%)?(?:,\s*RSSI:\s*([-\d/]+)\s*dBm)?",
    re.I,
)

def broadcast(event_type: str, data: Any):
    if not loop:
        return
    payload = json.dumps({"type": event_type, "data": data}, ensure_ascii=False)
    for q in list(subscribers):
        loop.call_soon_threadsafe(q.put_nowait, payload)


def touch_service(service: str, info_text: str):
    state["services"][service] = {
        "updated": datetime.now().strftime("%H:%M:%S"),
        "summary": info_text,
    }


def add_last_heard(entry: dict):
    if state["last_heard"]:
        prev = state["last_heard"][0]
        if (
            prev["callsign"] == entry["callsign"]
            and prev["target"] == entry["target"]
            and prev["time"] == entry["time"]
        ):
            return
    state["last_heard"].appendleft(entry)


def handle_json_topic(service: str, data: dict):
    if not data:
        return
    top_key = next(iter(data.keys()))
    inner = data[top_key] if isinstance(data[top_key], dict) else data

    action = str(inner.get("action") or inner.get("state") or "online")
    slot = f" TS{inner['slot']}" if "slot" in inner else ""
    net = f" ({inner['network']})" if "network" in inner else ""
    reflector = f" ({inner['reflector']})" if "reflector" in inner else ""
    touch_service(service, f"{top_key}{slot}: {action}{net}{reflector}")

    callsign = inner.get("source") or inner.get("callsign")
    target = inner.get("destination") or inner.get("target") or inner.get("tg")
    if callsign and action not in ("end", "idle", "stop", "lost"):
        state["active_tx"] = {
            "time": datetime.now().strftime("%H:%M:%S"),
            "service": service,
            "mode": f"{top_key}{slot}",
            "callsign": str(callsign).strip(),
            "target": str(target or "").strip(),
            "duration": "...",
            "ber": "-",
            "loss": "-",
        }
    elif action in ("end", "idle", "stop", "lost") and top_key != "link":
        if state["last_heard"] and "duration" in inner:
            latest = state["last_heard"][0]
            if latest["service"] == service:
                latest["duration"] = f"{float(inner['duration']):.1f}s"
                if "ber" in inner:
                    latest["ber"] = f"{float(inner['ber']):.2f}%"
                if "loss" in inner:
                    latest["loss"] = f"{float(inner['loss']):.0f}%"
        state["active_tx"] = None


def handle_log_topic(service: str, line: str):
    if service not in state["services"]:
        touch_service(service, "active (log)")
    else:
        state["services"][service]["updated"] = datetime.now().strftime("%H:%M:%S")

    for mode_name, rx_start, rx_end in (
        ("DMR", RE_DMR_START, RE_DMR_END),
        ("YSF", RE_YSF_START, RE_YSF_END),
        ("D-Star", RE_DSTAR_START, RE_DSTAR_END),
        ("NXDN", RE_NXDN_START, RE_NXDN_END),
        ("P25", RE_P25_START, RE_P25_END),
    ):
        m = rx_start.search(line)
        if m:
            if mode_name == "DMR":
                mode_label, call, tgt = f"DMR TS{m.group(1)}", m.group(2), m.group(3)
            else:
                mode_label, call, tgt = mode_name, m.group(1), m.group(2)
            state["active_tx"] = {
                "time": datetime.now().strftime("%H:%M:%S"),
                "service": service,
                "mode": mode_label,
                "callsign": call.strip(),
                "target": tgt.strip(),
                "duration": "...",
                "ber": "-",
                "loss": "-",
            }
            return True

        m = rx_end.search(line)
        if m:
            state["active_tx"] = None
            if mode_name == "DMR":
                mode_label = f"DMR TS{m.group(1)}"
                call, tgt, dur, loss, ber, rssi = m.group(2), m.group(3), m.group(4), m.group(5), m.group(6), m.group(7)
            else:
                mode_label = mode_name
                call, tgt, dur, loss, ber, rssi = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5), m.group(6)
            add_last_heard({
                "time": datetime.now().strftime("%H:%M:%S"),
                "service": service,
                "mode": mode_label,
                "callsign": call.strip(),
                "target": tgt.strip(),
                "duration": f"{dur}s",
                "loss": f"{loss}%" if loss is not None else "-",
                "ber": f"{ber}%" if ber is not None else "-",
                "rssi": (rssi.split("/")[0].strip() if rssi else "-"),
            })
            return True

    return False


def on_connect(client, userdata, flags, reason_code, properties=None):
    client.subscribe("+/json")
    client.subscribe("+/log")


def on_message(client, userdata, msg):
    parts = msg.topic.split("/", 1)
    service = parts[0]
    subtopic = parts[1] if len(parts) > 1 else ""
    payload_str = msg.payload.decode("utf-8", errors="replace").strip()

    if subtopic == "json":
        try:
            data = json.loads(payload_str)
            handle_json_topic(service, data)
            broadcast("state", get_snapshot())
        except json.JSONDecodeError:
            pass
    elif subtopic == "log":
        formatted_line = f"[{service}] {payload_str}"
        state["raw_logs"].appendleft(formatted_line)
        if handle_log_topic(service, payload_str):
            broadcast("state", get_snapshot())
        else:
            broadcast("log", formatted_line)


def get_snapshot():
    return {
        "services": state["services"],
        "active_tx": state["active_tx"],
        "last_heard": list(state["last_heard"]),
        "raw_logs": list(state["raw_logs"]),
    }


@app.on_event("startup")
async def startup_event():
    global loop
    loop = asyncio.get_running_loop()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect_async(MQTT_HOST, MQTT_PORT, 60)
    client.loop_start()


@app.get("/events")
async def sse_events():
    q = asyncio.Queue()
    subscribers.append(q)

    async def event_generator():
        try:
            yield f"data: {json.dumps({'type': 'state', 'data': get_snapshot()}, ensure_ascii=False)}\n\n"
            while True:
                msg = await q.get()
                yield f"data: {msg}\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            if q in subscribers:
                subscribers.remove(q)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/", response_class=HTMLResponse)
async def index():
    return (BASE_DIR / "index.html").read_text(encoding="utf-8")


if __name__ == "__main__":
    uvicorn.run(app, host=HTTP_HOST, port=HTTP_PORT, log_level="warning")
