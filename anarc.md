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



