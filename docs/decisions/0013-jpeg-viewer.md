# 0013: JPEG viewer on the HDMI display

Status: accepted, 2026-12-17. Amended the same day after the first
hardware test: console in graphics mode through a root unit, larger
`NO PHOTOS` text.

## Context

Photos are developed to `/media/RAW/JPEG/<clipfolder>.jpg` (ADR 0011).
The user wants to look at them on the HDMI display. Switching between the
live view and the photos has to be quick, so the camera keeps running.
DNGs are not shown.

cinepi-raw (revision `774402c`) draws the live view with its DRM preview.
It is the DRM master and shows the lores stream on an overlay plane. The
kernel console framebuffer `/dev/fb0` is the primary plane below it. Any
process in the `video` group can write `/dev/fb0`, but only the DRM master
can hide the overlay plane. A picture on `/dev/fb0` is covered by the live
view. cinepi-raw has no control to hide its preview.

The menu button is the only free input. A double click on it would delay
every single click (see ADR 0007).

## Options

How to get the photo on screen:

- **Stop cinepi-raw or restart it with `--nopreview`.** No patch, but the
  switch takes seconds and the camera state is lost.
- **Patch cinepi-raw to hide its preview plane on a Redis key, and draw
  the photo on `/dev/fb0` from the UI.** Small patch. The camera keeps
  running.
- **Patch cinepi-raw to load and show the JPEG itself.** More C++ in a
  fork we do not own. The UI would only send a path.

How to switch:

- **Double click on the menu button.** Delays every single click.
- **A second button.** One more wire. Single click, no delay.

The user chose the plane patch and a second button.

## Decision

### cinepi-raw patch

`scripts/patches/cinepi-raw/` holds patch files. `build-cinepi-base.sh`
resets the cinepi-raw checkout to the pinned revision and applies them in
name order. The revision in `versions.env` stays the upstream one.

The patch adds the Redis key `preview_visible`. `1` shows the preview,
`0` hides it. It follows the usual control path: `SET`, then `PUBLISH
cp_controls preview_visible`. While hidden, the DRM preview disables its
plane once and hands every frame straight back. Capture, recording and
`cp_stats` are not touched. cinepi-raw always starts with the preview
shown and does not read the key at startup.

### Viewer button

A push button on GPIO 6 (pin 31, ground on pin 34) is bound to the new
target `viewer.toggle`. A single press switches between live view and
viewer. `/dev/fb0` is a new HAL device with the capability `ImageSurface`,
bound to `viewer.display`. Both targets are optional. The viewer exists
only when both are bound and `config/post.yaml` gives the JPEG folder.

### Viewer

- Photos are the `*.jpg` files directly in the JPEG folder, sorted by
  name. Names start with the date and time of the shot, so this is shot
  order. `.partial` is never listed.
- Entering the viewer opens the newest photo. Turning the encoder moves
  through the photos: clockwise to newer, counterclockwise to older. It
  stops at both ends.
- The folder is listed again on entering and on every turn, so photos
  developed while the viewer is open show up. The current photo stays
  selected by name.
- The photo is scaled to fit the framebuffer and centred on black. The
  framebuffer size and pixel format come from sysfs. 16 and 32 bit are
  supported.
- Decoding and drawing run on a worker thread. The newest request wins,
  so fast turning skips photos.
- With no photo, the screen is black with the text `NO PHOTOS`, about a
  tenth of the screen height, in DejaVu Sans Bold. Without that font the
  PIL default font is used.
- Entering draws the photo first, then hides the preview. Leaving shows
  the preview first, then clears the framebuffer to black.

### Menu and trigger while viewing

- The OLED stays empty. The menu button does nothing. Later passes may use
  it for delete, favourite or metadata.
- The record trigger is ignored. Presses are dropped, releases still
  reach `RecordTrigger`.
- The viewer cannot be entered while a take runs or while the record
  button is held.

### Console

On the first hardware test the login prompt and the console cursor of tty1
showed in the photo. Both draw into `/dev/fb0`. In graphics mode, set with
the `KDSETMODE` ioctl, the kernel stops drawing console text.

A first attempt let the UI set the mode. On the Pi this failed with
`EPERM`: the kernel allows it only for the controlling tty or with
`CAP_SYS_TTY_CONFIG`, and the `tty` group is not enough.

The mode stays set after the process that set it exits. So a root oneshot
unit, `services/opencinematix-console.service`, runs
`scripts/console-mode.py graphics` at boot and `text` when stopped. It
starts after `getty@tty1`, because systemd resets the tty to text mode when
it starts getty. The UI needs no extra rights.

Disabling `getty@tty1` was the other option. It leaves kernel messages on
the screen.

### Start and stop

The UI sets `preview_visible` to `1` and clears the framebuffer at start.
If the viewer is open at shutdown, the UI shows the preview again.

## Consequences

cinepi-raw must be rebuilt with the patch. Without it the key does nothing
and the photo stays hidden behind the live view.

The build script discards local changes in the cinepi-raw checkout.

The photo is shown at the framebuffer resolution, which is the console
mode of the HDMI display.

While the console unit is active, tty1 shows no text on HDMI. To see the
console again, stop the unit. A local login on tty1 resets it to text mode
until the unit is restarted.

The live view always uses the 16:9 lores stream (`cinepi-start.sh`). In the
4:3 sensor modes the photo shows black bars left and right, and the live
view does not match the photo's framing. The user chose to keep it so.
