import asyncio
import json
import subprocess
import sys
from datetime import datetime
from bleak import BleakClient
from bleak.backends.device import BLEDevice

MAC = "45:41:6D:5E:56:4C"
UUID_8801 = "00008801-0000-1000-8000-00805f9b34fb"
UUID_8803 = "00008803-0000-1000-8000-00805f9b34fb"
CMD_GET_HR_29 = bytes.fromhex("ea04001d001801ef")  # Cmd 29: upload_data (hr_data_req=1)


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


def decode_hr_packet(pb: bytes) -> list[tuple[int, int]]:
    """Decode cmd=3003 Protobuf into a list of (timestamp, bpm) tuples."""
    readings = []
    i = 0
    while i < len(pb):
        tag, i = read_varint(pb, i)
        field_num, wire_type = tag >> 3, tag & 0x07
        if wire_type == 0:
            _, i = read_varint(pb, i)
        elif wire_type == 2:
            length, i = read_varint(pb, i)
            sub = pb[i : i + length]
            i += length
            if field_num == 2:
                ts, bpm, j = 0, 0, 0
                while j < len(sub):
                    stag, j = read_varint(sub, j)
                    sfield, swire = stag >> 3, stag & 0x07
                    if swire == 0:
                        sval, j = read_varint(sub, j)
                        if sfield == 1:
                            ts = sval
                        elif sfield == 2:
                            bpm = sval
                if ts > 0 and 0 < bpm < 255:
                    readings.append((ts, bpm))
        else:
            break
    return readings


async def fetch_hr() -> list[tuple[int, int]]:
    info = subprocess.run(
        ["bluetoothctl", "info", MAC], capture_output=True, text=True
    ).stdout
    if "LE.Connected: yes" not in info:
        return []

    dev_path = f"/org/bluez/hci0/dev_{MAC.replace(':', '_')}"
    device = BLEDevice(address=MAC, name="Anarc 1", details={"path": dev_path})

    done = asyncio.Event()
    readings: list[tuple[int, int]] = []

    def on_8803(_sender, data: bytearray):
        if len(data) >= 6 and data[0] == 0xEA and data[-1] == 0xEF:
            cmd_id = data[3] | (data[4] << 8)
            if cmd_id == 3003:
                readings.extend(decode_hr_packet(bytes(data[5:-1])))
                done.set()

    async with BleakClient(device, timeout=10.0) as client:
        await client.start_notify(UUID_8803, on_8803)
        await client.write_gatt_char(UUID_8801, CMD_GET_HR_29, response=False)
        try:
            await asyncio.wait_for(done.wait(), timeout=5.0)
        except asyncio.TimeoutError:
            pass

    readings.sort(key=lambda x: x[0], reverse=True)
    return readings


async def main():
    readings = await fetch_hr()
    waybar = "--waybar" in sys.argv

    if not readings:
        if waybar:
            print(json.dumps({"text": "Heart --", "tooltip": "Anarc 1 disconnected or no HR data"}))
        else:
            print("No HR data received (check LE.Connected: yes).")
        return

    latest_ts, latest_bpm = readings[0]
    latest_time = datetime.fromtimestamp(latest_ts).strftime("%H:%M:%S")

    if waybar:
        history = "\n".join(
            f"{datetime.fromtimestamp(ts).strftime('%H:%M:%S')}  {bpm} BPM"
            for ts, bpm in readings[:8]
        )
        print(json.dumps({
            "text": f"♥ {latest_bpm} BPM",
            "tooltip": f"Anarc 1 Heart Rate (last: {latest_time})\n\n{history}"
        }))
    else:
        print(f"Latest: {latest_bpm} BPM at {latest_time}")
        for ts, bpm in readings[:10]:
            print(f"  {datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')} -> {bpm} BPM")


if __name__ == "__main__":
    asyncio.run(main())