import asyncio
import subprocess
from bleak import BleakClient

MAC = "45:41:6D:5E:56:4C"
CHAR_8802 = "00008802-0000-1000-8000-00805f9b34fb"

# Map the exact hex packets you captured to Arch/Hyprland commands
ACTIONS = {
    "ea0400d1070801ef": ["notify-send", "Anarc 1", "Action 01 triggered!"],
    "ea0400d1070802ef": ["hyprctl", "dispatch", "workspace", "+1"],
    "ea0400d1070804ef": ["hyprctl", "dispatch", "workspace", "-1"],
}

def handle_rx(sender, data: bytearray):
    pkt = data.hex()
    print(f"[8802] {pkt}")
    if pkt in ACTIONS:
        subprocess.Popen(ACTIONS[pkt])

async def main():
    async with BleakClient(MAC) as client:
        print("Connected! Waiting for watch triggers...")
        await client.start_notify(CHAR_8802, handle_rx)
        while True:
            await asyncio.sleep(1)

asyncio.run(main())