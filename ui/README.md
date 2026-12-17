# ui

User interface.

First target is the OLED menu on the 1.3" I2C display with the EC11 rotary
encoder: ISO, shutter angle, FPS, white balance, preset, noise filter and sensor mode.

| File | Content |
| ---- | ------- |
| `app.py` | `MenuApp`, the `TARGETS` of the bindings and `main()` |
| `menu_controller.py` | browse and edit logic over the parameters |
| `menu.py` | list with a scrolling window |
| `async_display.py` | draws on its own thread, see [ADR 0004](../docs/decisions/0004-display-render-thread.md) |
| `record_trigger.py` | button gestures for photo and video |

`is_recording` is not in the menu. The record button is the only way to
start a take from the device.

The HDMI output is not driven from here. cinepi-raw renders the live preview
directly to DRM.

Talks only through `control/`. If the UI can be deleted and the camera is
still fully operable through the API and physical controls, the layering is
correct.

## Running

Run `python3 -m ui.app` from the repo root.

Devices and their bindings come from `config/controls.yaml`, including the
display rotation. The format is in
[ADR 0006](../docs/decisions/0006-controls-schema.md). Only devices that
have a binding are built. The display is drawn on its own thread, so input
never waits for I2C.

Stats messages go to the recorder first and then to the restorer. An error
in one handler is logged and does not stop the other. On the first frame
stats, and after a pause in stats, the last values from Redis are sent to
the camera. See [`control/`](../control/README.md). The Redis client is
closed last at shutdown.

The menu button is on GPIO 22. The PSH switch of the combo board is dead,
so a separate button sits on that pin. The encoder turns the selection, the
button enters and leaves edit mode.

## Record trigger

The record button is on GPIO 5. It is bound to `recording.trigger` and is
optional. See [ADR 0007](../docs/decisions/0007-record-trigger.md).
The state of a take comes from `Recorder`.

- Short press: take a photo.
- Hold for `hold_ms` (1500 ms, set in the binding and also the default in
  `ui/app.py`): start video.
- Press while a video runs: stop.

A photo is a clip of one frame. The recorder starts it half a frame period
after a `cp_stats` message and stops it at 1.5 periods. See
[`control/`](../control/README.md).

Recordings go to `/media/RAW`. It must be a mounted drive. Otherwise
cinepi-raw ignores `is_recording` and the UI cannot tell.

While a take runs, or photos are waiting for development, row 0 is a status
row and the menu has one row less. It shows `REC MM:SS` for video, `PHOTO`
for a photo and `DEV <n>` when the recorder is idle and `n` photos are
waiting or being developed. Video and photo take precedence over `DEV`. The
status row and the menu selection are both inverted. The row is redrawn every
250 ms, and at once when `n` changes.

## Preset and noise filter

The `PRESET` entry lists the labels from `config/presets.yaml`, `OFF` first.
The encoder walks them like an enum. The id of the preset is stored in Redis
under `preset`. `OFF` develops without a film style.

The `NOISE FILTER` entry has the values `OFF` and `ON`, stored in Redis
under `noise_filter`. See [`post/`](../post/README.md) for what it does.

The menu app takes the development queue from
`main`, see [`post/`](../post/README.md).
