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

Pins and display settings come from `config/controls.yaml`, including the
display rotation. The display is drawn on its own thread, so input never
waits for I2C.

The press button is on GPIO 22. The PSH switch of the combo board does not
work, so a separate button sits on that pin. GPIO 5 is kept for the record
trigger.
