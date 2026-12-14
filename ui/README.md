# ui

User interface.

First target is the OLED menu on the 1.3" I2C display with the EC11 rotary
encoder: looks, ISO, shutter angle, FPS, white balance and resolution.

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

The press button is on GPIO 22. The PSH switch of the combo board does not
work, so a separate button sits on that pin.

## Record trigger

The record button is on GPIO 5. It is bound to `recording.trigger` and is
optional. See [ADR 0007](../docs/decisions/0007-record-trigger.md).

- Short press: take a photo.
- Hold for `hold_ms` (default 500 ms, set in the binding): start video.
- Press while a video runs: stop.

While a take runs, row 0 is a status row and the menu has one row less. It
shows `REC MM:SS` for video and `PHOTO` for a photo. The status row and the
menu selection are both inverted. The row is redrawn every 250 ms.
