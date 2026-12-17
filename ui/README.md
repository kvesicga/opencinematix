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
| `viewer.py` | JPEG viewer on the HDMI framebuffer |

`is_recording` is not in the menu. The record button is the only way to
start a take from the device.

cinepi-raw renders the live preview to HDMI directly through DRM. The UI
only draws on HDMI in the JPEG viewer, see below.

Talks only through `control/`. If the UI can be deleted and the camera is
still fully operable through the API and physical controls, the layering is
correct.

## Running

Run `python3 -m ui.app`. The default config paths resolve against the repo
root, so the working directory does not matter.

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

Recordings go to `/media/RAW`, or the `media` folder from `config/post.yaml`.
It must be a mounted drive. Otherwise cinepi-raw ignores `is_recording`.
The UI checks `os.path.ismount` at start and on every tick. While it is
not a mount point and no take runs, row 0 shows `NO MEDIA` and record
presses are dropped. Releases still reach the trigger. The viewer still
works.

While a take runs, or photos are waiting for development, row 0 is a status
row and the menu has one row less. It shows `REC MM:SS` for video, `PHOTO`
for a photo and `DEV <n>` when the recorder is idle and `n` photos are
waiting or being developed. Video and photo take precedence over `DEV`. `NO MEDIA` shows only while idle
and replaces `DEV`. The
status row and the menu selection are both inverted. The row is redrawn every
250 ms, and at once when `n` changes.

## JPEG viewer

See [ADR 0013](../docs/decisions/0013-jpeg-viewer.md). The view button on
GPIO 6 (pin 31, ground on pin 34) is bound to `viewer.toggle`. The device
`hdmi` (`/dev/fb0`, capability `ImageSurface`) is bound to `viewer.display`.
Both are optional. The viewer exists only when both are bound and
`config/post.yaml` exists, because the JPEG folder is `media` plus `output`
from there.

- A press switches between live view and viewer. It is ignored while a take
  runs or the record button is held.
- Entering opens the newest photo. The encoder moves through the `*.jpg`
  files by name, clockwise to newer. It stops at both ends. The folder is
  listed again on every turn. With no current photo, for example after
  `NO PHOTOS`, a clockwise turn selects the newest photo and a
  counterclockwise turn the oldest.
- Decoding and drawing run on a worker thread. The newest request wins.
- The photo is scaled to fit the framebuffer and centred on black. With no
  photo the screen shows `NO PHOTOS` in large DejaVu Sans Bold text.
- The console unit (`services/opencinematix-console.service`) keeps console
  text off the HDMI image.
- The viewer hides the live view with `CameraState.show_preview`, which needs
  the patched cinepi-raw. The OLED is empty and the menu button does nothing.
- While viewing, `MenuApp.record_state` drops record button presses.
  Releases still reach `RecordTrigger`. `RecordTrigger.held` tells whether
  the button is down.
- At start the app shows the preview and clears the framebuffer. At shutdown
  an open viewer shows the preview again.

## Preset and noise filter

The `PRESET` entry lists the labels from `config/presets.yaml`, `OFF` first.
The encoder walks them like an enum. The id of the preset is stored in Redis
under `preset`. `OFF` develops without a film style.

The `NOISE FILTER` entry has the values `OFF` and `ON`, stored in Redis
under `noise_filter`. See [`post/`](../post/README.md) for what it does.

The menu app takes the development queue from
`main`, see [`post/`](../post/README.md).
