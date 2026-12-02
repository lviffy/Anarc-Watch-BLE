import asyncio
import json
import subprocess
from datetime import datetime
from pathlib import Path
from bleak import BleakClient
from bleak.backends.device import BLEDevice

MAC = "45:41:6D:5E:56:4C"
UUID_8801 = "00008801-0000-1000-8000-00805f9b34fb"
UUID_8803 = "00008803-0000-1000-8000-00805f9b34fb"
CACHE_FILE = Path.home() / ".cache" / "anarc_stats.json"
POLL_INTERVAL = 60  # seconds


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
    flag, readings, i = 3, [], 0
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
    return {"connected": False, "battery": None, "charging": False, "today_raw": {}, "hr": []}


def save_cache(data: dict) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(CACHE_FILE)


async def run_daemon():
    cache = load_cache()
    dev_path = f"/org/bluez/hci0/dev_{MAC.replace(':', '_')}"

    while True:
        info = subprocess.run(["bluetoothctl", "info", MAC], capture_output=True, text=True).stdout
        if "LE.Connected: yes" not in info:
            cache["connected"] = False
            save_cache(cache)
            print("Waiting for LE.Connected: yes...", flush=True)
            await asyncio.sleep(5)
            continue

        device = BLEDevice(address=MAC, name="Anarc 1", details={"path": dev_path})
        ack_queue: asyncio.Queue[tuple[int, int]] = asyncio.Queue()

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
                    save_cache(cache)
                elif cmd_id == 40:
                    cache["today_raw"] = decode_varints(pb)
                    save_cache(cache)
            elif ch == "8803" and cmd_id == 3003:
                flag, readings = decode_hr_packet(pb)
                if readings:
                    merged = {ts: bpm for ts, bpm in cache.get("hr", [])}
                    for ts, bpm in readings:
                        merged[ts] = bpm
                    cache["hr"] = sorted(merged.items(), key=lambda x: x[0], reverse=True)[:20]
                    save_cache(cache)
                ack_queue.put_nowait((cmd_id, flag))

        try:
            async with BleakClient(device, timeout=15.0) as client:
                cache["connected"] = True
                save_cache(cache)
                await client.start_notify(UUID_8801, on_rx)
                await client.start_notify(UUID_8803, on_rx)
                print("Connected to Anarc 1. Polling every 60s...", flush=True)

                while client.is_connected:
                    await client.write_gatt_char(UUID_8801, build_frame(2, {1: 9}), response=False)
                    await asyncio.sleep(0.3)
                    await client.write_gatt_char(UUID_8801, build_frame(2, {1: 40}), response=False)
                    await asyncio.sleep(0.3)
                    await client.write_gatt_char(UUID_8801, build_frame(29, {3: 1}), response=False)

                    # Drain any 8803 ACKs for 3 seconds, then sleep until next poll
                    for _ in range(30):
                        while not ack_queue.empty():
                            cid, flg = ack_queue.get_nowait()
                            await client.write_gatt_char(
                                UUID_8803, build_frame(3000, {1: cid, 2: flg}), response=False
                            )
                        await asyncio.sleep(0.1)

                    print(
                        f"[{datetime.now().strftime('%H:%M:%S')}] "
                        f"Bat={cache['battery']}% HR={cache['hr'][0][1] if cache['hr'] else '--'}",
                        flush=True,
                    )
                    await asyncio.sleep(POLL_INTERVAL)
        except Exception as e:
            print(f"BLE disconnected ({e}). Retrying in 5s...", flush=True)
            cache["connected"] = False
            save_cache(cache)
            await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(run_daemon())