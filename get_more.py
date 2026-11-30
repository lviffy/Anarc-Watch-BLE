import asyncio
import subprocess
from bleak import BleakClient
from bleak.backends.device import BLEDevice

MAC = "45:41:6D:5E:56:4C"
UUID_8801 = "00008801-0000-1000-8000-00805f9b34fb"
UUID_8803 = "00008803-0000-1000-8000-00805f9b34fb"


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


def decode_proto(buf: bytes) -> list[tuple[int, object]]:
    out, i = [], 0
    while i < len(buf):
        tag, i = read_varint(buf, i)
        field_num, wire_type = tag >> 3, tag & 0x07
        if wire_type == 0:
            val, i = read_varint(buf, i)
            out.append((field_num, val))
        elif wire_type == 2:
            length, i = read_varint(buf, i)
            sub = buf[i : i + length]
            i += length
            sub_fields, j = {}, 0
            while j < len(sub):
                stag, j = read_varint(sub, j)
                sfield, swire = stag >> 3, stag & 0x07
                if swire == 0:
                    sval, j = read_varint(sub, j)
                    sub_fields[sfield] = sval
                else:
                    break
            out.append((field_num, sub_fields if sub_fields else sub.hex()))
        else:
            break
    return out


async def main():
    info = subprocess.run(["bluetoothctl", "info", MAC], capture_output=True, text=True).stdout
    if "LE.Connected: yes" not in info:
        print(
            "LE is not connected. Run:\n"
            f"  sudo systemctl restart bluetooth && sleep 2 && bluetoothctl connect {MAC}"
        )
        return

    dev_path = f"/org/bluez/hci0/dev_{MAC.replace(':', '_')}"
    device = BLEDevice(address=MAC, name="Anarc 1", details={"path": dev_path})
    ack_queue: asyncio.Queue[tuple[int, int]] = asyncio.Queue()

    def handle_rx(sender, data: bytearray):
        ch = sender.uuid[4:8]
        if len(data) >= 6 and data[0] == 0xEA and data[-1] == 0xEF:
            cmd_id = data[3] | (data[4] << 8)
            decoded = decode_proto(bytes(data[5:-1]))
            print(f"[{ch}] cmd={cmd_id} | len={len(data)} | {decoded[:4]}", flush=True)
            if ch == "8803" and cmd_id >= 3001:
                # Echo the incoming e_common_flag (field 1) back in cmd=3000
                flag = next((v for k, v in decoded if k == 1 and isinstance(v, int)), 3)
                ack_queue.put_nowait((cmd_id, flag))
        else:
            print(f"[{ch}] chunk len={len(data)}", flush=True)

    async with BleakClient(device, timeout=15.0) as client:
        await client.start_notify(UUID_8801, handle_rx)
        await client.start_notify(UUID_8803, handle_rx)

        # 1. Battery (cmd=2 -> id=9)
        await client.write_gatt_char(UUID_8801, build_frame(2, {1: 9}), response=False)
        await asyncio.sleep(0.5)

        # 2. Request Steps(1), Sleep(2), HR(3), SpO2(6), Stress(7), RestingHR(10)
        await client.write_gatt_char(
            UUID_8801, build_frame(29, {1: 1, 2: 1, 3: 1, 6: 1, 7: 1, 10: 1}), response=False
        )

        end_time = asyncio.get_event_loop().time() + 10.0
        while asyncio.get_event_loop().time() < end_time:
            try:
                cmd_id, flag = await asyncio.wait_for(ack_queue.get(), timeout=1.0)
                await client.write_gatt_char(
                    UUID_8803, build_frame(3000, {1: cmd_id, 2: flag}), response=False
                )
            except asyncio.TimeoutError:
                pass


if __name__ == "__main__":
    asyncio.run(main())








    