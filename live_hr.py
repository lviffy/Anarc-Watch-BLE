import asyncio
import subprocess
from bleak import BleakClient
from bleak.backends.device import BLEDevice

MAC = "45:41:6D:5E:56:4C"
UUID_8801 = "00008801-0000-1000-8000-00805f9b34fb"
UUID_8802 = "00008802-0000-1000-8000-00805f9b34fb"
UUID_8803 = "00008803-0000-1000-8000-00805f9b34fb"

CMD_GET_HR_49 = bytes.fromhex("ea040031000803ef")  # Cmd 49: only_get_big_data (hr_data=3)
CMD_GET_HR_29 = bytes.fromhex("ea04001d001801ef")  # Cmd 29: upload_data (hr_data_req=1)


def handle_rx(sender, data: bytearray):
    ch = sender.uuid[4:8]
    if len(data) >= 6 and data[0] == 0xEA and data[-1] == 0xEF:
        cmd_id = data[3] | (data[4] << 8)
        print(f"[{ch}] cmd={cmd_id} | len={len(data)} | raw={data.hex()}", flush=True)
    else:
        print(f"[{ch}] chunk len={len(data)} | raw={data.hex()}", flush=True)


async def main():
    info = subprocess.run(
        ["bluetoothctl", "info", MAC], capture_output=True, text=True
    ).stdout
    if "LE.Connected: yes" not in info:
        print(
            "LE is not connected. Run:\n"
            f"  sudo systemctl restart bluetooth && sleep 2 && bluetoothctl connect {MAC}"
        )
        return

    dev_path = f"/org/bluez/hci0/dev_{MAC.replace(':', '_')}"
    device = BLEDevice(address=MAC, name="Anarc 1", details={"path": dev_path})

    async with BleakClient(device, timeout=15.0) as client:
        for uuid in (UUID_8801, UUID_8802, UUID_8803):
            await client.start_notify(uuid, handle_rx)

        print("Requesting HR data via cmd 49...", flush=True)
        await client.write_gatt_char(UUID_8801, CMD_GET_HR_49, response=False)
        await asyncio.sleep(2.5)

        print("Requesting HR data via cmd 29...", flush=True)
        await client.write_gatt_char(UUID_8801, CMD_GET_HR_29, response=False)

        print("Listening for 10 seconds...", flush=True)
        await asyncio.sleep(10)


if __name__ == "__main__":
    asyncio.run(main())