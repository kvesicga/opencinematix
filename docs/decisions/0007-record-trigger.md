# 0007: Record trigger for photo and video

Status: accepted, 2026-12-14

## Context

A push button on GPIO 5 (pin 29, ground on pin 30) is meant to start and
stop recording. It bounces now and then. It has to serve both photo and
video.

cinepi-raw (revision `774402c`) has no still command. Its only recording
control is `is_recording`: `1` starts a clip, `0` ends it. Each clip is a
folder of DNG frames. A photo can only be a very short clip.

cinepi-raw publishes JSON on `cp_stats` once per frame. `frameCount` is the
index of the last encoded frame. Right after a start it can still hold the
value of the previous clip, as cinemate also observed.

`is_recording` is hidden from the menu (ADR 0005). The OLED shows the menu
only, so a running take is not visible.

## Options

How to choose between photo and video:

- **A menu entry.** Clear, but switching takes several steps and is easy
  to forget.
- **Short and long press.** No menu step. Video starts after the hold time,
  not at once.
- **Double click to switch.** Delays every single click.

The user chose short and long press.

How to end a photo:

- **After a fixed time.** Simple. The number of frames is not guaranteed.
- **On the first new frame in `cp_stats`.** One or two frames per photo.
  Needs the stats channel in the client.

The user chose the first new frame.

How to show a take on the OLED:

- **A status row above the menu.** The menu stays usable for live values.
- **A full screen view.** Clear, but the menu is blocked.
- **The whole screen inverted.** No room for the running time.

The user chose the status row.

## Decision

### Gesture

`ui/record_trigger.py` holds `RecordTrigger`. It receives the button state
through `TwoState.on_state` and calls the recorder. It knows no GPIO.

- Idle, press, release before `hold_ms`: take a photo.
- Idle, press held for `hold_ms`: start video when the time is reached,
  while the button is still down. The release that follows does nothing.
- Video running, press: stop on the press edge. The release does nothing.
- Photo running: presses are ignored.
- A press while the trigger still counts the button as down starts a new
  gesture. A lost release edge cannot block the trigger.

`hold_ms` comes from the binding (ADR 0006), default 500. It must be a
positive integer, otherwise `RecordTrigger` raises `ValueError` at startup. The timer is
injected, so tests need no sleeps. Bounce is handled in the driver by the
bounce time on both edges.

### Recorder

`control/recorder.py` holds `Recorder`. It owns the take, not the menu or
the button. State is `idle`, `photo` or `video`.

- `start_video()` sets `is_recording` true through `CameraState` and notes
  the start time from an injected clock.
- `stop_video()` sets it false.
- `take_photo()` notes the last `frameCount` seen as the baseline and sets
  `is_recording` true. The first stats message with `frameCount >= 1` and
  a value different from the baseline ends the photo. If none arrives
  within 2 s, the photo ends anyway and a warning is logged. If that stop
  fails, the state becomes `video`. The status row then shows the take that
  is still running, and the next press stops it.
- Each call is ignored in a state where it makes no sense.
- If `CameraState.set` raises, the error is logged and the state does not
  change.
- At startup, `is_recording` already true means `video`, timed from app
  start.
- Listeners are told after every state change, outside the recorder lock.

`RedisClient` subscribes to a second channel, `stats_channel`, default
`cp_stats`. Each message is parsed as JSON and passed to `on_stats`.
Invalid JSON and JSON that is not an object are logged and dropped. Echo suppression applies to the
controls channel only.

### Display

`MenuApp` takes the recorder. While a take runs, row 0 is a status row and
the menu gets one row less.

- Video: `REC MM:SS`, minutes not capped.
- Photo: `PHOTO`.
- Status row and menu selection are both drawn inverted.

`TextSurface.show(lines, selected)` accepts a single row, `None` or a tuple
of rows for `selected`. `OledDisplay` inverts every listed row.
`AsyncDisplay` passes it through unchanged.

`MenuApp.tick()` redraws while a take runs. `main` calls it every 250 ms.
Unchanged frames are skipped by `AsyncDisplay`. A recorder state change
redraws at once.

## Consequences

A photo is a clip folder with one or two DNGs, next to the video clips. A
real still command in cinepi-raw would replace this without touching the
gesture or the display.

The baseline rule assumes cinepi-raw either keeps the old index or resets
it to 0 when a clip starts. A photo directly after another photo may get a
second frame. This needs a check on the hardware.

`Recorder` holds its lock while it writes to Redis. A stalled Redis
therefore also stalls redraws of the status row. Redis is local, so this
is accepted for now.

Video starts 500 ms after the press. The hold time is one config value.

A change of `is_recording` by another client is not followed yet. The
status row then shows a stale state until the next press.
