```markdown
# Layers Anarc 1 — Arch Linux / Hyprland BLE Companion Context

Verified hardware, Bluetooth Low Energy (BLE) GATT layout, packet framing, and Arch Linux connection notes for building Linux widgets, daemons, and companion apps for the **Layers Anarc 1** smartwatch.

---

## 1. Environment & Target Hardware

* **Watch:** Layers Anarc 1 (1.85" AMOLED, `390 × 450` px, Bluetooth 5.2, proprietary closed OS, no public SDK)
* **Watch MAC Address:** `45:41:6D:5E:56:4C`
* **Host OS:** Arch Linux running Hyprland (Wayland)
* **Project Directory:** `/home/lviffy/Projects/anarc/`
* **Python / BLE Stack:** Python 3.14 + `python-bleak` (BlueZ D-Bus backend)

---

## 2. Verified BlueZ Connection Procedure (Arch Linux)

**Known Quirk:** The watch stops advertising when connected to a phone or when BlueZ holds a stale cache, causing `BleakClient(MAC)` to fail with `BleakDeviceNotFoundError`.

**Reliable Connection Sequence:**
1. Turn **OFF** Bluetooth on the paired smartphone so it does not reclaim the connection.
2. Restart BlueZ and connect explicitly via `bluetoothctl` before running `bleak`:
   ```bash
   sudo systemctl restart bluetooth && sleep 2
   bluetoothctl connect 45:41:6D:5E:56:4C

```

3. Confirm `LE 45:41:6D:5E:56:4C Connected: yes` (`Role: peripheral`), then launch Python `bleak` scripts.

---

## 3. Verified GATT Services & Characteristics

The Anarc 1 **does not** expose standard Bluetooth Battery (`0x2A19`) or Heart Rate (`0x2A37`) services. All telemetry and controls run over proprietary vendor UUIDs.

### Standard Services

| Service UUID | Characteristic UUID | Properties | Read Value |
| --- | --- | --- | --- |
| `00001800-...` (GAP) | `00002a00-...` | `read`, `write` | `416e617263` (`"Anarc"`) |
| `00001800-...` (GAP) | `00002a01-...` | `read`, `write` | `c000` |
| `00001800-...` (GAP) | `00002a04-...` | `read` | `0700070002002c01` |
| `00001800-...` (GAP) | `00002aa6-...` | `read` | `01` |
| `00001801-...` (GATT) | `00002a05-...` | `read`, `indicate` | `05001d00` |

### Proprietary Vendor Services

* **Primary Command / Telemetry Service:** `00008800-0000-1000-8000-00805f9b34fb`
* `00008801-0000-1000-8000-00805f9b34fb` — `['write-without-response', 'notify']`
* `00008802-0000-1000-8000-00805f9b34fb` — `['write-without-response', 'notify']` **(Confirmed active watch → PC notification channel)**
* `00008803-0000-1000-8000-00805f9b34fb` — `['write-without-response', 'notify']`


* **Secondary Service (Likely Bulk / Watch Faces / OTA):** `00009900-0000-1000-8000-00805f9b34fb`
* `00009901-0000-1000-8000-00805f9b34fb` — `['write-without-response', 'notify']`
* `00009902-0000-1000-8000-00805f9b34fb` — `['write-without-response']`



---

## 4. Verified BLE Packet Framing (`00008802`)

All captured packets from `00008802` follow a consistent binary frame:

```text
[ 0xEA ] [ LEN_LO ] [ LEN_HI ] [ PAYLOAD (LEN bytes) ] [ 0xEF ]

```

* **Header:** `0xEA` (`234`)
* **Length:** 2-byte little-endian unsigned integer specifying payload byte count
* **Footer:** `0xEF` (`239`)

### Captured Live Packets (Watch → PC on `8802`)

| Raw Hex | Length | Payload | Observed Behavior |
| --- | --- | --- | --- |
| `ea0500d607088504ef` | 5 | `d6 07 08 85 04` | Initial connection/status event |
| `ea0400d1070801ef` | 4 | `d1 07 08 01` | Watch action trigger (`01`) |
| `ea0400d1070802ef` | 4 | `d1 07 08 02` | Watch action trigger (`02`) |
| `ea0400d1070804ef` | 4 | `d1 07 08 04` | Watch action trigger (`04`) |
| `ea0200d107ef` | 2 | `d1 07` | Action release / stop signal |

---

## 5. Working Python Reference (`bleak`)

```python
import asyncio
from bleak import BleakClient

MAC = "45:41:6D:5E:56:4C"
CHAR_8802 = "00008802-0000-1000-8000-00805f9b34fb"

def handle_rx(sender, data: bytearray):
    print(f"[{sender.uuid[4:8]}] hex={data.hex()} | bytes={list(data)}")

async def main():
    async with BleakClient(MAC) as client:
        await client.start_notify(CHAR_8802, handle_rx)
        while True:
            await asyncio.sleep(1)

asyncio.run(main())

```

---

## 6. Next Steps / Build Roadmap

1. **Map Watch → PC Events:** Log isolated actions on the watch (Find Phone, Camera, Media, Heart Rate, SpO2) while subscribed to `8801`, `8802`, `8803`, and `9901`.
2. **Reverse-Engineer PC → Watch Opcodes:** Decompile the Android **Layers Watch App** APK using `jadx` and search for `8800` / `8801` / `8802` / `0xEA` to extract write commands for:
* Vibrate / Find Watch
* Push Linux notifications (`dunst` / `mako` via D-Bus `org.freedesktop.Notifications`)
* Query battery level, daily steps, and live heart rate
* Sync time and weather


3. **Target Architecture:**
* **Background Daemon (`systemd --user`):** Manages BlueZ auto-reconnect, BLE framing, SQLite local logging, and D-Bus notification forwarding.
* **Frontend / Widgets:** Waybar / Eww / Quickshell module for Hyprland, or a standalone Linux companion app (Python GTK4 / Tauri + `btleplug` / Rust).



```

```