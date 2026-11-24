import asyncio
from bleak import BleakClient

MAC = "45:41:6D:5E:56:4C"

async def main():
    async with BleakClient(MAC) as client:
        for service in client.services:
            print(f"\n[Service] {service.uuid} ({service.description})")
            for char in service.characteristics:
                val = ""
                if "read" in char.properties:
                    try:
                        raw = await client.read_gatt_char(char.uuid)
                        val = f" -> {raw.hex()} ({list(raw)})"
                    except Exception as e:
                        val = f" -> err: {e}"
                print(f"  [Char] {char.uuid} | {char.properties}{val}")

asyncio.run(main())
