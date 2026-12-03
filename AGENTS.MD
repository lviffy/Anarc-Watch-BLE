
# Layers Anarc 1 — Linux BLE Telemetry Harness

## 1. Project Overview & Architecture
Extract live and historical telemetry (Battery, Heart Rate, Steps/Activity) from a **Layers Anarc 1** smartwatch on **Arch Linux + Hyprland** over Bluetooth Low Energy (BLE) and expose it to desktop widgets (Waybar/Eww/Quickshell) with zero UI blocking.

```text
[Layers Anarc 1] ──(BLE GATT 8801/8803)──▶ [anarc_daemon.py (systemd user)]
                                                     │
                                          atomic write (60s poll)
                                                     ▼
                                       ~/.cache/anarc_stats.json
                                                     │
                                           instant read (<5ms)
                                                     ▼
                                       [anarc_waybar.py] ──▶ Waybar

```

**Why a persistent daemon?**
Exiting a `BleakClient` context manager tears down the BlueZ LE link. Keeping one long-lived `BleakClient` in `anarc_daemon.py` preserves the connection, drains the watch's stop-and-wait sync queue, and persists readings locally so widgets never block on BLE I/O or drop to `--` when the watch's unsynced queue is empty.

---

## 2. Environment & File Map

* **Device:** Layers Anarc 1 (`45:41:6D:5E:56:4C`)
* **Host:** Arch Linux, Hyprland, BlueZ (`bluetoothctl`), Python 3.14 + `python-bleak`
* **Project Root:** `/home/lviffy/Projects/anarc/`
* `anarc_daemon.py` — Persistent BLE poller (60s interval), writes `~/.cache/anarc_stats.json`
* `anarc_waybar.py` — Fast JSON reader for Waybar (`--waybar` format)
* `apk/decompiled/sources/` — Decompiled `com.layers.layerswatch` APK (`jadx`)
* BLE SDK: `com/layers/taihe_bluetooth/` (EastApex / Taihe protocol)
* Protobufs: `proto2java/EastapexS8800C880*.java`




* **Systemd Unit:** `~/.config/systemd/user/anarc-daemon.service`
* **Local Cache:** `~/.cache/anarc_stats.json`

---

## 3. Critical BlueZ / Bleak Invariants (Do Not Violate)

1. **Dual-Mode Bluetooth (`BREDR` vs `LE`):**
* GATT requires `LE.Connected: yes` (verify with `bluetoothctl info 45:41:6D:5E:56:4C | grep Connected`).
* Standard `bluetoothctl connect` often connects Classic (`BREDR`) only.
* **Known-Good LE Bring-Up:**
```bash
bluetoothctl disconnect 45:41:6D:5E:56:4C
sudo systemctl restart bluetooth && sleep 2
bluetoothctl connect 45:41:6D:5E:56:4C

```




2. **Direct D-Bus Attach (No Scanning):**
* Once `LE.Connected: yes`, the watch stops advertising. Passing the raw MAC string to `BleakClient(MAC)` triggers a scan and fails with `BleakDeviceNotFoundError`.
* Always construct a `BLEDevice` with the BlueZ D-Bus object path so Bleak attaches directly to the existing connection:
```python
dev_path = f"/org/bluez/hci0/dev_{MAC.replace(':', '_')}"
device = BLEDevice(address=MAC, name="Anarc 1", details={"path": dev_path})
async with BleakClient(device, timeout=15.0) as client: ...

```




3. **Never Close `BleakClient` Between Polls:**
* One-shot scripts disconnect the LE link on exit. All BLE reads/writes must go through `anarc_daemon.py`.



---

## 4. Reverse-Engineered BLE Protocol (EastApex / Taihe)

### 4.1 GATT Layout

No standard Bluetooth Battery (`0x180F`) or Heart Rate (`0x180D`) profiles exist. All traffic uses vendor service **`00008800-0000-1000-8000-00805f9b34fb`**:

| Channel | UUID | Direction / Role |
| --- | --- | --- |
| **`8801`** | `00008801-0000-1000-8000-00805f9b34fb` | Command write (PC → Watch) & ACK / instant read notify (Watch → PC) |
| **`8802`** | `00008802-0000-1000-8000-00805f9b34fb` | Unsolicited events: `cmd=2001` (status), `cmd=2002` (crown press), `cmd=2006` (MTU), `cmd=2007` (real-time), `cmd=2008` (sport) |
| **`8803`** | `00008803-0000-1000-8000-00805f9b34fb` | Bulk health data sync (`cmd=3001+`) & ACK write (`cmd=3000`) |
| **`9901`** | `00009901-0000-1000-8000-00805f9b34fb` | OTA firmware / watchface transfers |

### 4.2 Binary Packet Framing

All packets on `8801`, `8802`, and `8803` wrap Protobuf bytes in a 6-byte frame:

```text
[ 0xEA ] [ LEN_LO ] [ LEN_HI ] [ CMD_LO ] [ CMD_HI ] [ PROTOBUF_BYTES ] [ 0xEF ]

```

* `LEN` = little-endian `uint16` = `2 + len(PROTOBUF_BYTES)`
* `CMD` = little-endian `uint16` command ID
* **Standard ACK (`8801`, `cmd=1`):** Protobuf field `1` = echoed `CMD`, field `2` = `ResultCode` (`0`/omitted = success, `1` = fail).
* **Protobuf Zero-Omission:** Protobuf omits fields whose value is `0` (e.g., `charging=0` or `steps=0` will not appear in the payload).

### 4.3 Verified Working Commands

| Metric | Write Channel & Frame | Response Channel & Schema |
| --- | --- | --- |
| **Battery** | `8801`: `cmd=2`, `{1: 9}` | `8801` `cmd=9`: field `1` = charging (`1`=yes, omitted=`0`), field `2` = battery `%` |
| **Today's Activity** | `8801`: `cmd=2`, `{1: 40}` | `8801` `cmd=40` (`TodaySportData`): field `1`=steps, `2`=calories, `3`=distance, `4`=duration (empty `{}` when all 0) |
| **HR History Sync** | `8801`: `cmd=29`, `{3: 1}` | `8803` `cmd=3003`: field `1` = `e_common_flag` (`0`=begin, `1`=proceed, `2`=end, `3`=begin_end); repeated field `2` = `{1: unix_ts, 2: bpm}` |
| **8803 Queue ACK** | `8803`: `cmd=3000`, `{1: rx_cmd_id, 2: rx_flag}` | Advances/clears the watch's unsynced queue. **Must echo `rx_flag**`, otherwise the watch retransmits indefinitely. |

### 4.4 Additional Known `cmd=29` (`ud8801_upload`) Request Fields

`1`: `sport_data_req` | `2`: `sleep_data_req` | `3`: `hr_data_req` (verified) | `4`: `gps_data_req` | `5`: `multi_sports_data_req` | `6`: `blood_oxygen_data_data_req` | `7`: `stress_data_req` | `8`: `step_freq_data_req` | `9`: `step_pace_data_req` | `10`: `resting_hr_data_req`.
*(Note: `cmd=29` only returns unsynced records. Once ACKed with `cmd=3000`, the queue is empty until new data is recorded.)*

### 4.5 Additional Known `cmd=2` (`read_currency`) IDs (from `SendData.java`)

`9`: `battery_info` | `15`: `daily_goal` | `17`: `heart_rate_check` (auto-HR interval config) | `40`: `todayData` | `44`: `features` | `50`: `sleep_blood_monitor` | `51`: `stress_monitor` | `66`: `body_temp` | `67`: `ambient_temp`.

### 4.6 Confirmed Firmware Limitations

* **`cmd=48` (`startCheck` / remote HR trigger):** `ea0600300008011001ef` is rejected by Anarc 1 firmware with `cmd=1 | {1: 48, 2: 1}` (`fail`). Remote LED measurement is not supported.
* **`cmd=52` (`startRealTimeDataReport`):** ACKed with success, but does not passively stream `cmd=2007` (stubbed in companion app).

---

## 5. Cache Contract (`~/.cache/anarc_stats.json`)

Written atomically (`*.tmp` → `os.replace`) by `anarc_daemon.py`:

```json
{
  "connected": true,
  "battery": 22,
  "charging": false,
  "today_raw": {"1": 1240, "2": 45, "3": 850},
  "hr": [
    [1796259240, 65],
    [1796258893, 79]
  ]
}

```

* `hr` is a list of `[unix_timestamp, bpm]` pairs sorted descending, capped at the 20 most recent readings.

---

## 6. Operational Runbook

* **Start / Restart Daemon:**
```bash
systemctl --user daemon-reload
systemctl --user enable --now anarc-daemon.service
journalctl --user -u anarc-daemon.service -f

```


* **Test Waybar Output:**
```bash
/bin/python /home/lviffy/Projects/anarc/anarc_waybar.py

```


* **Waybar Module (`~/.config/waybar/config.jsonc`):**
```jsonc
"custom/anarc": {
    "exec": "/bin/python /home/lviffy/Projects/anarc/anarc_waybar.py",
    "return-type": "json",
    "interval": 10,
    "format": "{}",
    "tooltip": true
}

```



---

## 7. Next Engineering Tasks (For Agent Extension)

1. **Configure Auto-HR Interval (`id=17` / `heart_rate_check`):** Inspect `EastapexS8800C8801$ud8801_hr_check.java` in `apk/decompiled/sources/proto2java/` to set automatic HR polling (e.g., every 5 minutes) via `8801`.
2. **Decode Additional `8803` Metrics:** Add parsers for `cmd=3001` (Steps), `cmd=3002` (Sleep), `cmd=3006` (SpO2), `cmd=3007` (Stress), and `cmd=3010` (Resting HR) in `anarc_daemon.py`.
3. **Verify `cmd=40` Units:** Confirm scaling factors for `calories` (field 2) and `distance` (field 3) once non-zero daily activity is recorded.
4. **Auto-Reconnect Logic:** Optionally trigger `bluetoothctl connect 45:41:6D:5E:56:4C` from `anarc_daemon.py` when `LE.Connected: yes` drops.

```

```