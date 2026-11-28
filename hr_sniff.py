import asyncio
import subprocess
from datetime import datetime
from bleak import BleakClient

MAC = "45:41:6D:5E:56:4C"
NOTIFY_UUIDS = [
    "00008801-0000-1000-8000-00805f9b34fb",
    "00008802-0000-1000-8000-00805f9b34fb",
    "00008803-0000-1000-8000-00805f9b34fb",
    "00009901-0000-1000-8000-00805f9b34fb",
]

def handle_rx(sender, data: bytearray):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] [{sender.uuid[4:8]}] hex={data.hex()} | dec={list(data)}", flush=True)

async def main():
    print("Bringing up BLE link via bluetoothctl...", flush=True)
    subprocess.run(["bluetoothctl", "disconnect", MAC], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["bluetoothctl", "connect", MAC], check=True)

    async with BleakClient(MAC, timeout=15.0) as client:
        for uuid in NOTIFY_UUIDS:
            await client.start_notify(uuid, handle_rx)
        print("Connected & listening! Start a Heart Rate reading on your watch.", flush=True)
        while client.is_connected:
            await asyncio.sleep(1)

asyncio.run(main())