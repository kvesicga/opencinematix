# OpenCinematix

A modular cinema camera platform for the Raspberry Pi, with its own user
interface and post-processing pipeline. It builds on
[cinepi-raw](https://github.com/cinepi/cinepi-raw) as the recording backend.

The project is deliberately not tied to a single sensor. The current setup
uses the HQ Camera Module (IMX477). The architecture is meant to accommodate
other sensors and additional hardware.

## What it is and what it is not

OpenCinematix uses cinepi-raw as the backend for RAW recording and talks to
it exclusively over Redis. Everything above that layer is written from
scratch: menu navigation, control logic, presets and post-processing.

This is explicitly **not** a fork of the
[cinepi-sdk](https://github.com/cinepi/cinepi-sdk) and **not** a copy of
[cinemate](https://github.com/Tiramisioux/cinemate). Cinemate serves as a
structural reference and as a source for Pi 4 specific details, but its code
is not adopted. This repository has its own history.

## Hardware

The setup currently in use. It is not meant as a constraint.

| Component        | Model                                             |
| ---------------- | ------------------------------------------------- |
| Board            | Raspberry Pi 4B Rev 1.4, 8 GB                     |
| Sensor           | HQ Camera Module (IMX477) on CSI port `cam0`      |
| HDMI             | mode of the attached display (tested at 1280×720 and 1920×1080), live view or JPEG viewer |
| Display          | Estardyn 1.3" OLED, SH1106, I²C `0x3c`, portrait  |
| Controls         | EC11 rotary encoder, menu, record and view button |
| Operating system | Raspberry Pi OS Lite (Bookworm), 64-bit           |

The two displays serve separate purposes. HDMI shows the live preview of the
sensor image, or the developed photos in the JPEG viewer. The OLED holds the
menu: ISO, shutter angle, FPS, white balance and sensor mode.

### Pins (BCM)

| Function      | GPIO      | Note                                   |
| ------------- | --------- | -------------------------------------- |
| Encoder A, B  | 17, 27    | rest state A=0, B=1                    |
| Menu button   | 22        | PSH switch of the combo board is dead  |
| Record button | 5         | pin 29, ground on pin 30               |
| View button   | 6         | pin 31, ground on pin 34               |
| OLED          | I²C bus 1 | address `0x3c`, `rotate: 1` (portrait) |

The pins are set in [`config/controls.yaml`](config/controls.yaml).

### Sensor modes (IMX477)

The target for the Pi 4 is **2028×1080 at 12 bit**. 4K is not realistic on
this platform, since the Pi 4 uses the VC4 ISP rather than the Pi 5's PiSP.
All modes are in [`config/sensors/imx477.yaml`](config/sensors/imx477.yaml).

| Mode        | Format          | Max FPS |
| ----------- | --------------- | ------- |
| 2028×1080   | `SRGGB12_CSI2P` | 62.8    |
| 2028×1520   | `SRGGB12_CSI2P` | 45.2    |
| 4056×3040   | `SRGGB12_CSI2P` | 11.7    |

## Architecture

Redis acts as both **message bus and single source of truth** for the camera
state. Any process able to speak Redis is therefore a first-class client. The
OLED menu is simply another subscriber and never needs to know about
cinepi-raw directly.

```
                        ┌─────────────────┐
   SET <key> <value>    │                 │    SUBSCRIBE cp_controls
   PUBLISH cp_controls  │                 │    GET <key>
  ┌────────────────────▶│                 │◀────────────────────┐
  │                     │      Redis      │                     │
  │  ┌──────────────────│                 │─────────────────┐   │
  │  │  SUBSCRIBE       │  state +        │   PUBLISH       │   │
  │  │  cp_controls     │  pub/sub bus    │   cp_stats      │   │
  │  ▼                  └─────────────────┘                 ▼   │
┌──────────────┐                                      ┌──────────────┐
│  cinepi-raw  │                                      │  OLED menu   │
│              │                                      │  (Python)    │
│  recording + │                                      │  EC11 + I²C  │
│ HDMI preview │                                      └──────────────┘
└──────────────┘
```

### Control path (bidirectional)

A state change always consists of two steps:

```
SET <key> <value>
PUBLISH cp_controls <key>
```

The published message carries **only the key name, not the value**. Receivers
fetch the current value themselves via `GET <key>`. The message is pure
notification, not data transport, which keeps Redis the single source of
truth.

### Stats path (unidirectional)

cinepi-raw publishes once per frame:

```
PUBLISH cp_stats <json>
```

The payload includes `framerate`, `colorTemp`, `focus`, `frameCount`,
`bufferSize` and timestamps, among others.

### Echo suppression

On a bus where everyone listens, a client also receives its own messages
back. Without a countermeasure this creates feedback loops.

Whoever writes a value records the key in a `local_updates` set and discards
the matching message when it comes back. Every client written for this project
has to implement the same guard.

## Repository layout

Layered, each layer depending only on the one below it. Each folder has its
own README.

| Folder | Content |
| ------ | ------- |
| [`ui/`](ui/README.md) | OLED menu app and record trigger |
| [`control/`](control/README.md) | Redis client, camera state, recorder, restorer |
| [`core/`](core/README.md) | parameter model |
| [`core/hal/`](core/hal/README.md) | capability contracts, drivers, bindings |
| [`config/`](config/README.md) | controls, parameters, presets, post settings, sensor modes |
| [`tests/`](tests/README.md) | tests that run without camera hardware |
| [`scripts/`](scripts/README.md) | install, build, start and probe scripts |
| [`post/`](post/README.md) | darktable photo development in a background queue |
| [`services/`](services/README.md) | systemd units (console unit, autostart planned) |
| [`hardware/`](hardware/README.md) | PCB and mechanical design files (empty) |
| [`docs/build-pi4.md`](docs/build-pi4.md) | build log for the Pi 4 |
| [`docs/decisions/`](docs/decisions/README.md) | architecture decision records |
| [`docs/measurements/`](docs/measurements/README.md) | throughput, drop rate, thermal data |

There is no capture layer in this repository. cinepi-raw fills that role and
is built from source by `scripts/build-cinepi-base.sh`. The build applies the
patch in `scripts/patches/cinepi-raw/`, which adds the Redis key
`preview_visible`: `1` shows the live preview, `0` hides it. The JPEG viewer
needs it.

## Status

Working: the build of cinepi-raw for Pi 4 and IMX477, the Redis client and
camera state, and the OLED menu with encoder and menu button. The record
button takes photos and videos. The last values and sensor mode are restored
at start. Photos are developed to JPEG with darktable in a background queue,
with a preset and a noise filter setting chosen in the menu.

Not started: autostart services, hardware design files and measurements.

### Known limitations

Kept on purpose, see [ADR 0014](docs/decisions/0014-cleanup-before-hardware.md).

- Photo timing under heavy CPU load can give 0 or 2 DNGs.
- `Recorder` holds its lock during Redis writes.
- The coordinator can drop a job when a photo ends and the next one starts before its listener runs.
- Shutdown can take up to about 10 s while a develop worker waits for a DNG.
- Viewer: a record press can slip through in a microsecond window while entering.
- Viewer: leaving briefly blocks the menu.
- Viewer: the folder is listed on every turn.

Everything has to be built from source. The prebuilt SDK images are not
usable on the Pi 4, since the cinepi-sdk officially supports the Pi 5 only.

## Setup

[`scripts/install.sh`](scripts/README.md) brings a fresh Raspberry Pi OS Lite
(Bookworm, 64-bit) to a working state. Clone the repository, run the script
as the normal user (not root, it uses `sudo`), then reboot:

```bash
git clone https://github.com/kvesicga/opencinematix.git
cd opencinematix
scripts/install.sh
sudo reboot
```

It installs packages, adds the user to the `gpio`, `i2c` and `video` groups,
sets the boot options, adds the `/media/RAW` mount with hotswap, builds cinepi-raw,
installs the console unit and runs the tests. Every stage can run again.
`scripts/install.sh list` prints the stages. `scripts/install.sh boot media`
runs only the named ones. Changed system files get a backup next to them. See
[ADR 0015](docs/decisions/0015-install-script.md).

Autostart is not set up. Start cinepi-raw and the UI by hand.

## Running the menu

Start cinepi-raw first (see below), then run:

```bash
python3 -m ui.app
```

The UI can be started from any directory. Its config paths resolve against
the repo root.

Recordings go to `/media/RAW`. It must be a mounted drive. Otherwise
cinepi-raw ignores `is_recording` and nothing is written. The UI checks the
mount and shows `NO MEDIA` on the OLED while it is missing. Record presses
are dropped then. The stick must be exFAT with the label `RAW`. The install
script mounts it by label. The setup uses a Kingston DataTraveler 3.0 on
USB 3.

Record button: short press takes a photo, holding for 1.5 s starts video,
a press while recording stops it. View button: switches the HDMI display
between the live view and the JPEG viewer, the encoder moves through the
photos. Details in [`ui/`](ui/README.md).

The install script sets up the console unit, which keeps console text off the
HDMI image, see [`services/`](services/README.md). It also installs darktable
and OpenCV for photo development.

Each recorded photo is developed to a JPEG in `/media/RAW/JPEG`. The `PRESET`
menu entry picks a film style, `OFF` develops without one. The `NOISE FILTER` entry
reduces chroma noise (`OFF`, `ON`). See [`post/`](post/README.md). Without
`config/post.yaml` nothing is developed.

When the first frame stats arrive, the menu sends its last values to the
camera. It does so again when stats resume after a pause.

Tests:

```bash
python3 -m pytest
```

The Redis tests need the `redis-server` binary. They start a private server
and do not touch a running Redis.

## Running cinepi-raw

List cameras:

```bash
cinepi-raw --list-cameras
```

Live preview on HDMI, 2028×1080 at 12 bit:

```bash
cinepi-raw --cam-port cam0 \
           --mode 2028:1080:12:P --width 2028 --height 1080 \
           --lores-width 1280 --lores-height 720 \
           -p 0,30,1920,1020 \
           -t 10000
```

Both `--mode` and the lores options are required. Without `--mode` the run
aborts with `Invalid sensor configuration request`. Without the lores options
the preview stays black, because it draws from the lores stream.

The `:P` packing suffix is the Pi 4 form. Pi 5 uses `:U`.

`scripts/cinepi-start.sh` starts it with the same options and no timeout.
It takes the mode from `CAM_MODE`, else from the last mode in Redis, else
2028:1080:12:P. Width and height follow the mode. If the Redis key `cg_rb`
is missing or empty, it sets it to `3.5,1.5` first.

Start and stop recording over Redis:

```bash
redis-cli SET is_recording 1
redis-cli PUBLISH cp_controls is_recording
```

## Documentation

The build process is in [`docs/build-pi4.md`](docs/build-pi4.md), including the
Pi 4 specifics that differ from the Pi 5. Decisions are in
[`docs/decisions/`](docs/decisions/README.md).
