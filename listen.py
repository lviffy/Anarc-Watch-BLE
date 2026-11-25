import asyncio
from bleak import BleakClient

MAC = "45:41:6D:5E:56:4C"
NOTIFY_UUIDS = [
    "00008801-0000-1000-8000-00805f9b34fb",
    "00008802-0000-1000-8000-00805f9b34fb",
    "00008803-0000-1000-8000-00805f9b34fb",
    "00009901-0000-1000-8000-00805f9b34fb",
]

def handle_rx(sender, data: bytearray):
    print(f"[{sender.uuid[4:8]}] hex={data.hex()} | bytes={list(data)}")

async def main():
    async with BleakClient(MAC) as client:
        print(f"Connected to {MAC}. Subscribing to notifications...")
        for uuid in NOTIFY_UUIDS:
            await client.start_notify(uuid, handle_rx)
        print("Listening... Tap Find Phone, Camera, or Heart Rate on your watch (Ctrl+C to stop).")
        while True:
            await asyncio.sleep(1)

asyncio.run(main())