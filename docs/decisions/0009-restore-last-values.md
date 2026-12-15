# 0009: Restore the last values when the camera starts

Status: accepted, 2026-12-15

## Context

The menu reads its values from Redis. The system Redis keeps them across
reboots: it saves to disk, and cinepi-raw calls `BGSAVE` after every
control message. The menu therefore shows the last values after a restart.

The camera does not use all of them. At startup cinepi-raw (revision
`774402c`) reads `width`, `height`, `fps`, `iso`, `shutter_s` and `awb`
from Redis. It does not read `shutter_a`, which is the key the menu
writes. It parses `fps` as an integer, so `23.976` becomes `23`. Missing
keys get defaults, existing keys are left alone. The menu showed a stored
shutter angle that only took effect after the next change.

cinepi-raw never publishes on `cp_controls`. It publishes `cp_stats` once
per frame while the camera runs. It also sets `cinepi_ready_cam0`, but
that key is written once and survives restarts, so it is no start signal.

`scripts/cinepi-start.sh` always starts with `--mode 2028:1080:12:P`. A
mode chosen in the menu is lost on the next start. Changing the mode at
runtime needs `cam_init`, which restarts the camera.

## Options

Where the values live:

- **Redis, as now.** Nothing new to store. A flushed Redis loses them.
- **A file of our own.** Survives a flushed Redis. More code and writes to
  the SD card.

The user chose Redis.

When to send them:

- **At app start.** Lost if cinepi-raw is not running yet.
- **On the first `cp_stats` message.** Works in both start orders. Lost
  when cinepi-raw restarts while the app runs.
- **On the first `cp_stats` message and whenever stats resume after a
  pause.** Also covers a restart of cinepi-raw.

The user chose the third.

How to restore the sensor mode:

- **The app sends it with `cam_init`.** The preview goes black on every
  restore.
- **The start script reads it from Redis.** The camera starts in the right
  mode, with no restart.
- **Not at all.** The menu can show a mode the camera does not run.

The user chose the start script.

## Decision

### Restorer

`control/restorer.py` holds `Restorer(camera, registry, clock, gap)`.
`clock` defaults to `time.monotonic`, `gap` to 2 seconds.

`handle_stats(stats)` restores when it sees its first stats message, and
again when more than `gap` seconds passed since the previous one. Other
messages do nothing.

A restore sends every parameter that has a menu entry, except those of
type `mode`. `is_recording` has no menu entry and is never sent.

- Parameters with `live: false` go first, then the live ones, each group
  in file order. cinepi-raw computes the exposure from `shutter_a` and the
  current frame rate, so `fps` must arrive before `shutter_a`.
- Each value is read with `CameraState.get` and written back with
  `CameraState.set`. That is a `SET` plus a `PUBLISH`, so cinepi-raw
  applies it.
- A missing value is skipped.
- A value that cannot be read, fails validation or is blocked while
  recording is logged and skipped. The other parameters are still sent.

### App

`main` passes each stats message to the recorder first and then to the
restorer. The recorder's photo timing depends on it. An error in one
receiver is logged and does not stop the other.

At shutdown, `main` closes the Redis client last. `RedisClient.close()`
waits at most 2 seconds for the listener thread and logs a warning if it
is still running.

### Start script

`scripts/cinepi-start.sh` takes the mode from, in this order:

1. `CAM_MODE` from the environment
2. the `mode` key in Redis, read with `redis-cli`
3. `2028:1080:12:P`

A value from Redis is used only if it matches `W:H:B:P` or `W:H:B:U` with
numbers for width, height and bit depth. Anything else falls back to the
default, since cinepi-raw exits on a malformed mode. `CAM_WIDTH` and
`CAM_HEIGHT` default to the width and height of the chosen mode. Arguments
to the script still override everything.

## Consequences

After a start the camera runs with the values the menu shows. The preview
may change once, shortly after the first frame.

A restart of cinepi-raw while the app runs is noticed once stats resume
after the pause. A pause in stats for any other reason also triggers a
restore. Sending values the camera already has does no harm.

A flushed Redis loses the values. The camera then starts with the
defaults of cinepi-raw.

The mode in Redis is trusted if it has the right shape. A shape that is
valid but unknown to the sensor still makes cinepi-raw fail.
