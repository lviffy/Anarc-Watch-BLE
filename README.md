# Anarc Watch BLE (`Layers Anarc 1` on Linux)

Reverse-engineered Bluetooth Low Energy (BLE) companion tools and persistent telemetry daemon for the **Layers Anarc 1** smartwatch on **Linux / Hyprland** (`BlueZ` + `python-bleak`).

Because the Layers Anarc 1 does not expose standard Bluetooth SIG Battery (`0x180F`) or Heart Rate (`0x180D`) services, all telemetry and watch events are communicated over proprietary **EastApex / Taihe** GATT channels (`00008800-...`) using framed Protobuf payloads.

---

## Features

- **Persistent BLE Daemon (`anarc_daemon.py`)**: Maintains a single long-lived `BleakClient` connection, polls battery, daily activity, and unsynced heart-rate history every 60 seconds, ACKs the watch's sync queue (`cmd=3000`), and atomically writes telemetry to `~/.cache/anarc_stats.json`.
- **Waybar & CLI Telemetry (`anarc_stats.py`, `gets_hr.py`)**: Outputs Waybar-compatible JSON (`--waybar`) with battery, charging state, steps, and recent heart-rate history tooltip, falling back to cached values when offline.
- **Hyprland Action Triggers (`hypr_trigger.py`)**: Maps watch-to-PC notifications on characteristic `8802` to desktop notifications (`notify-send`) and Hyprland workspace switching (`hyprctl`).
- **BLE Discovery & Protocol Probes (`anarc.py`, `listen.py`, `hr_sniff.py`, `live_hr.py`, `get_more.py`)**: Standalone scripts for enumerating GATT services, sniffing raw notifications, and decoding Protobuf packets.

---

## Requirements

- **OS / Bluetooth**: Linux with `BlueZ` (`bluetoothctl`)
- **Python**: Python 3.10+ and [`bleak`](https://github.com/hbldh/bleak)
- **Optional (Desktop Integration)**: Hyprland (`hyprctl`), `libnotify` (`notify-send`), Waybar

Install `bleak` (Arch Linux or pip):

```bash
# Arch Linux
sudo pacman -S python-bleak

# Or via pip/venv
pip install bleak
```

> **Note:** Update `MAC = "45:41:6D:5E:56:4C"` in the scripts to match your own watch's Bluetooth MAC address.

---

## BlueZ LE Connection Setup

The Layers Anarc 1 stops advertising once paired/connected, so passing a raw MAC address directly to `BleakClient(MAC)` can fail with `BleakDeviceNotFoundError` or connect Classic Bluetooth (`BREDR`) without GATT.

1. Turn off Bluetooth on the paired phone so it does not reclaim the watch.
2. Bring up the LE link via `bluetoothctl`:

```bash
bluetoothctl disconnect 45:41:6D:5E:56:4C
sudo systemctl restart bluetooth && sleep 2
bluetoothctl connect 45:41:6D:5E:56:4C
```

3. Verify that **LE** is connected before starting the daemon:

```bash
bluetoothctl info 45:41:6D:5E:56:4C | grep Connected
# Expected to include: LE.Connected: yes
```

The daemon and newer scripts attach directly to BlueZ's D-Bus object path (`/org/bluez/hci0/dev_<MAC_WITH_UNDERSCORES>`) without scanning.

---

## Telemetry Daemon (`anarc_daemon.py`)

### Why a persistent daemon?

- **Preserves the BlueZ LE link**: Closing a `BleakClient` session tears down the LE connection; keeping one persistent client avoids repeated reconnect handshakes.
- **Drains the watch's stop-and-wait sync queue**: Heart rate records (`cmd=3003` on `8803`) are only sent while unsynced and must be acknowledged (`cmd=3000`) with the echoed `e_common_flag` so the watch advances its queue without retransmitting forever.
- **Zero-blocking desktop widgets**: Status bars can read `~/.cache/anarc_stats.json` instantaneously instead of waiting on BLE I/O or losing readings once the watch's unsynced queue is drained.

### How it works

1. Checks `bluetoothctl info <MAC>` for `LE.Connected: yes` (if disconnected, sets `"connected": false` in cache and retries every **5s**).
2. Attaches to `/org/bluez/hci0/dev_45_41_6D_5E_56_4C` with `BleakClient` and subscribes to notifications on `8801` and `8803`.
3. Every **60 seconds** (`POLL_INTERVAL = 60`), sends three requests on `8801`:
   - `cmd=2`, `{1: 9}` → Battery percentage (`cmd=9`, field `2`) and charging state (field `1 == 1`).
   - `cmd=2`, `{1: 40}` → Today's activity summary (`cmd=40`: field `1` = steps, `2` = calories, `3` = distance).
   - `cmd=29`, `{3: 1}` → Unsynced heart-rate history (`cmd=3003` on `8803`).
4. Drains `ack_queue` for 3 seconds, writing `cmd=3000` (`{1: cmd_id, 2: flag}`) on `8803` for received HR batches.
5. Merges new `(unix_timestamp, bpm)` readings into the cache, keeps the **20 most recent** readings sorted descending, and atomically writes `~/.cache/anarc_stats.json` via `anarc_stats.tmp` → `replace()`.

### Running the daemon

Run directly in a terminal:

```bash
python anarc_daemon.py
```

Or run it as a `systemd --user` service by creating `~/.config/systemd/user/anarc-daemon.service`:

```ini
[Unit]
Description=Layers Anarc 1 BLE Telemetry Daemon
After=bluetooth.target

[Service]
Type=simple
ExecStart=/usr/bin/python /home/lviffy/Projects/anarc/anarc_daemon.py
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
```

Enable and monitor logs:

```bash
systemctl --user daemon-reload
systemctl --user enable --now anarc-daemon.service
journalctl --user -u anarc-daemon.service -f
```

### Cache Format (`~/.cache/anarc_stats.json`)

```json
{
  "connected": true,
  "battery": 78,
  "charging": false,
  "today_raw": {"1": 1240, "2": 45, "3": 850},
  "hr": [
    [1796259240, 65],
    [1796258893, 79]
  ]
}
```

- `connected`: Whether the daemon currently holds an active `BleakClient` LE session.
- `battery` / `charging`: Latest battery percentage and charging status.
- `today_raw`: Raw Protobuf fields from `cmd=40` (`"1"` = steps, `"2"` = calories, `"3"` = distance; omitted by Protobuf when `0`).
- `hr`: Up to 20 `[unix_timestamp, bpm]` pairs sorted newest first.

---

## Waybar & CLI Usage

### Combined Stats (`anarc_stats.py`)

> **Important:** Because `anarc_stats.py` opens its own `BleakClient` session, do not run it concurrently with `anarc_daemon.py` if your BlueZ link rejects simultaneous GATT clients. When running the daemon, prefer a lightweight script that reads `~/.cache/anarc_stats.json` directly for Waybar.

```bash
# Human-readable CLI output
python anarc_stats.py

# Waybar JSON output
python anarc_stats.py --waybar
```

### Heart Rate Only (`gets_hr.py`)

```bash
python gets_hr.py
python gets_hr.py --waybar
```

---

## Protocol Summary

All vendor traffic uses service `00008800-0000-1000-8000-00805f9b34fb` with little-endian framing:

```text
[ 0xEA ] [ LEN_LO ] [ LEN_HI ] [ CMD_LO ] [ CMD_HI ] [ PROTOBUF_BYTES ] [ 0xEF ]
```

- `8801`: Command writes (`cmd=2` read requests, `cmd=29` data upload requests) and instant responses/ACKs (`cmd=1`, `cmd=9`, `cmd=40`).
- `8802`: Unsolicited watch events (e.g. `ea0400d1070801ef` / `02` / `04` action triggers used by `hypr_trigger.py`).
- `8803`: Bulk health data sync (`cmd=3003` HR) and host ACK writes (`cmd=3000`).
- `9900` / `9901`: Secondary OTA / watchface service.

See [AGENTS.MD](AGENTS.MD) and [anarc.md](anarc.md) for full packet captures, Protobuf field mappings, and firmware notes.

---

## Repository Structure

| File | Purpose |
| --- | --- |
| `anarc_daemon.py` | Persistent BLE poller writing `~/.cache/anarc_stats.json` every 60s |
| `anarc_stats.py` | One-shot battery, activity, and HR collector with `--waybar` JSON output |
| `gets_hr.py` | Standalone `cmd=29` / `cmd=3003` heart-rate fetcher & decoder |
| `get_more.py` | Multi-metric `cmd=2` / `cmd=29` Protobuf probe with `cmd=3000` ACK loop |
| `live_hr.py` | Probe for `cmd=49` and `cmd=29` HR requests using BlueZ D-Bus attach |
| `hypr_trigger.py` | Maps `8802` watch notifications to `notify-send` / `hyprctl` commands |
| `hr_sniff.py` | Timestamped notification sniffer with `bluetoothctl` reconnect |
| `listen.py` | Raw notification listener across `8801`, `8802`, `8803`, and `9901` |
| `anarc.py` | GATT service and characteristic discovery script |
| `AGENTS.MD` | Architecture overview, BlueZ invariants, protocol spec, and next tasks |
| `anarc.md` | Initial hardware, GATT UUID, and `8802` packet capture notes |
