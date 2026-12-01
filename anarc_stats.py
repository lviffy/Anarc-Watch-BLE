import asyncio
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from bleak import BleakClient
from bleak.backends.device import BLEDevice

MAC = "45:41:6D:5E:56:4C"
UUID_8801 = "00008801-0000-1000-8000-00805f9b34fb"
UUID_8803 = "00008803-0000-1000-8000-00805f9b34fb"
CACHE_FILE = Path.home() / ".cache" / "anarc_stats.json"


def encode_varint(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def build_frame(cmd_id: int, fields: dict[int, int]) -> bytes:
    pb = bytearray()
    for field_num, val in fields.items():
        pb.extend(encode_varint((field_num << 3) | 0))
        pb.extend(encode_varint(val))
    length = 2 + len(pb)
    return (
        bytes([0xEA, length & 0xFF, (length >> 8) & 0xFF, cmd_id & 0xFF, (cmd_id >> 8) & 0xFF])
        + bytes(pb)
        + bytes([0xEF])
    )


def read_varint(buf: bytes, i: int) -> tuple[int, int]:
    val, shift = 0, 0
    while i < len(buf):
        b = buf[i]
        i += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    return val, i


def decode_varints(buf: bytes) -> dict[int, int]:
    fields, i = {}, 0
    while i < len(buf):
        tag, i = read_varint(buf, i)
        field_num, wire_type = tag >> 3, tag & 0x07
        if wire_type == 0:
            val, i = read_varint(buf, i)
            fields[field_num] = val
        elif wire_type == 2:
            length, i = read_varint(buf, i)
            i += length
        else:
            break
    return fields


def decode_hr_packet(pb: bytes) -> tuple[int, list[tuple[int, int]]]:
    flag = 3
    readings = []
    i = 0
    while i < len(pb):
        tag, i = read_varint(pb, i)
        field_num, wire_type = tag >> 3, tag & 0x07
        if wire_type == 0:
            val, i = read_varint(pb, i)
            if field_num == 1:
                flag = val
        elif wire_type == 2:
            length, i = read_varint(pb, i)
            sub = pb[i : i + length]
            i += length
            if field_num == 2:
                f = decode_varints(sub)
                ts, bpm = f.get(1, 0), f.get(2, 0)
                if ts > 0 and 0 < bpm < 255:
                    readings.append((ts, bpm))
        else:
            break
    return flag, readings


def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            return json.loads(CACHE_FILE.read_text())
        except Exception:
            pass
    return {"battery": None, "charging": False, "today_raw": {}, "hr": []}


def save_cache(data: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(json.dumps(data))


async def fetch_all() -> tuple[bool, dict]:
    cache = load_cache()
    info = subprocess.run(["bluetoothctl", "info", MAC], capture_output=True, text=True).stdout
    if "LE.Connected: yes" not in info:
        return False, cache

    dev_path = f"/org/bluez/hci0/dev_{MAC.replace(':', '_')}"
    device = BLEDevice(address=MAC, name="Anarc 1", details={"path": dev_path})

    got_bat, got_today, got_hr = asyncio.Event(), asyncio.Event(), asyncio.Event()
    ack_queue: asyncio.Queue[tuple[int, int]] = asyncio.Queue()
    new_hr: list[tuple[int, int]] = []

    def on_rx(sender, data: bytearray):
        if len(data) < 6 or data[0] != 0xEA or data[-1] != 0xEF:
            return
        ch = sender.uuid[4:8]
        cmd_id = data[3] | (data[4] << 8)
        pb = bytes(data[5:-1])

        if ch == "8801":
            if cmd_id == 9:
                f = decode_varints(pb)
                cache["charging"] = f.get(1, 0) == 1
                cache["battery"] = f.get(2)
                got_bat.set()
            elif cmd_id == 40:
                cache["today_raw"] = decode_varints(pb)
                got_today.set()
        elif ch == "8803" and cmd_id == 3003:
            flag, readings = decode_hr_packet(pb)
            new_hr.extend(readings)
            ack_queue.put_nowait((cmd_id, flag))
            got_hr.set()

    async with BleakClient(device, timeout=10.0) as client:
        await client.start_notify(UUID_8801, on_rx)
        await client.start_notify(UUID_8803, on_rx)

        await client.write_gatt_char(UUID_8801, build_frame(2, {1: 9}), response=False)
        await asyncio.sleep(0.25)
        await client.write_gatt_char(UUID_8801, build_frame(2, {1: 40}), response=False)
        await asyncio.sleep(0.25)
        await client.write_gatt_char(UUID_8801, build_frame(29, {3: 1}), response=False)

        try:
            await asyncio.wait_for(
                asyncio.gather(got_bat.wait(), got_today.wait(), got_hr.wait()),
                timeout=3.5,
            )
        except asyncio.TimeoutError:
            pass

        while not ack_queue.empty():
            cid, flg = ack_queue.get_nowait()
            await client.write_gatt_char(UUID_8803, build_frame(3000, {1: cid, 2: flg}), response=False)

    if new_hr:
        merged = {ts: bpm for ts, bpm in cache.get("hr", [])}
        for ts, bpm in new_hr:
            merged[ts] = bpm
        cache["hr"] = sorted(merged.items(), key=lambda x: x[0], reverse=True)[:20]

    save_cache(cache)
    return True, cache


async def main():
    waybar = "--waybar" in sys.argv
    connected, res = await fetch_all()

    bat = res.get("battery")
    chg = "⚡" if res.get("charging") else ""
    today = res.get("today_raw") or {}
    steps = today.get("1", today.get(1, 0))
    calories = today.get("2", today.get(2, 0))
    distance = today.get("3", today.get(3, 0))

    hr_list = res.get("hr", [])
    if hr_list:
        latest_ts, latest_bpm = hr_list[0]
        latest_time = datetime.fromtimestamp(latest_ts).strftime("%H:%M:%S")
    else:
        latest_bpm, latest_time = "--", "N/A"

    if waybar:
        status = "" if connected else " (offline)"
        history = "\n".join(
            f"{datetime.fromtimestamp(ts).strftime('%H:%M:%S')}  {bpm} BPM"
            for ts, bpm in hr_list[:6]
        )
        tooltip = (
            f"Anarc 1{status}  |  Battery: {bat}%{chg}\n"
            f"Steps: {steps}  |  Cal: {calories}  |  Dist: {distance}\n\n"
            f"Recent Heart Rate (last: {latest_time}):\n{history}"
        )
        print(json.dumps({
            "text": f"♥ {latest_bpm}  👟 {steps}  🔋 {bat}%{chg}",
            "tooltip": tooltip,
        }))
    else:
        print(f"Connected: {connected}")
        print(f"Battery: {bat}% {'(charging)' if res.get('charging') else '(discharging)'}")
        print(f"Today raw fields (cmd=40): {today}")
        print(f"Latest HR: {latest_bpm} BPM at {latest_time} (cached: {len(hr_list)} readings)")


if __name__ == "__main__":
    asyncio.run(main())