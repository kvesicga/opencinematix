# control

Redis client and control plane.

Talks to cinepi-raw over Redis, which is both the message bus and the single
source of truth for camera state. Translates between the parameter registry
in `core/` and the wire protocol.

Two paths:

- **Controls**, bidirectional. `SET <key> <value>` then
  `PUBLISH cp_controls <key>`. The message carries only the key name.
  Receivers fetch the value with `GET <key>`.
- **Stats**, inbound only. cinepi-raw publishes JSON on `cp_stats` once per
  frame.

Every writer must suppress its own echo. Record the key in a `local_updates`
set on write and discard the matching message when it comes back, otherwise
the bus feeds back on itself.

Testable without hardware against a local Redis instance.

## redis_client.py

`RedisClient` wraps the two paths above. `set()` writes the value and
publishes the key in one call, so the second step cannot be forgotten.

```python
from control.redis_client import RedisClient

def on_change(key, value):
    print(key, value)

client = RedisClient(on_change = on_change)
client.set("iso", 800)
client.get("iso")          # "800", Redis stores everything as text
```

| Parameter | Default | Purpose |
| --------- | ------- | ------- |
| `host` | `127.0.0.1` | Redis server |
| `port` | `6379` | Redis port |
| `db` | `0` | database number |
| `channel` | `cp_controls` | pub/sub channel |
| `on_change` | `None` | called with key and value on remote changes |
| `stats_channel` | `cp_stats` | pub/sub channel for frame stats |
| `on_stats` | `None` | called with the parsed JSON of each stats message |

The listener runs in a daemon thread. Own writes are suppressed, so
`on_change` only fires for changes made by others. A suppression entry is
consumed by one message, so the next change to the same key is reported
normally.

The client also subscribes to `stats_channel`. Each message is parsed as
JSON and passed to `on_stats`. Invalid JSON is logged and dropped. Echo
suppression applies to the controls channel only.

`close()` stops the listener thread, unsubscribes both channels and closes
the pubsub and the connection. It is idempotent and safe to call from a
callback. The listener polls with a 0.1 s timeout, so shutdown normally takes
about that long. `close()` waits at most 2 s (`JOIN_TIMEOUT`) for the listener
and logs a warning if it is still running.

Not yet handled: reconnection after a dropped connection, and type
conversion.

## camera_state.py

`CameraState` ties the registry and the client together. Callers use
parameter names, not Redis keys, and values are validated before they are
written.

```python
from control.camera_state import CameraState
from control.redis_client import RedisClient
from core.parameters import ParameterRegistry

camera = CameraState(ParameterRegistry("config/parameters.yaml"), RedisClient())

camera.set("iso", 1600)
camera.get("iso")                       # 1600, as an int
camera.set("sensor_mode", "2028x1520x12")
camera.set("iso", 6400)                 # raises ValueError
```

Registry and client are passed in rather than created here, so tests can
supply a client bound to a different database.

An invalid value raises `ValueError` and nothing is written. This matters:
cinepi-raw terminates on a malformed mode string, so the check is the last
line of defence.

### Sensor mode

Setting a mode writes three keys and then triggers a reinit, all verified
against a running camera.

The `mode` key must use the colon form, `2028:1520:12:P`. The parser in
cinepi-raw reads it with `sscanf("%u:%u:%u:%c")`, so any other separator
throws `Invalid mode` and kills the process.

`camera.get("sensor_mode")` turns the colon form back into the mode key,
for example `2028x1520x12`. An unknown mode gives `None`.

Writing the keys alone does nothing. The handler for `mode` only updates
options in memory and never sets `cameraInit_`, so `cam_init` has to follow.
The preview goes black briefly while the camera restarts.

`shutter_s` is not written back when the shutter angle changes, even though
cinepi-raw recomputes it internally. Only `shutter_a` is reliable.

### White balance

cinepi-raw only treats `awb` as AWB on or off, so white balance is set
through colour gains. See [ADR 0010](../docs/decisions/0010-white-balance-kelvin.md).

- `auto` writes `awb` = 1.
- A Kelvin value writes `awb` = 0, then `cg_rb` as `"r,b"` with the gains
  from `kelvin_to_gains`.

Then `wb_user` is written. For a Kelvin value `awb` must end at 0 in Redis,
because only then does cinepi-raw take the gains from `cg_rb` at its next
start.

The live view changes. The DNG stores the gains as the `AsShotNeutral` tag.
The raw pixel data does not change.

### Remote changes

Pass `on_change` to be told when another client writes a value. The callback
receives a parameter name and a converted value, not a Redis key and text.

```python
def on_change(parameter, value):
    print(parameter, value)          # "shutter_angle", 90.0

menu = CameraState(registry, RedisClient(), on_change = on_change)
```

`CameraState` inserts itself between the client and the caller, translating
the key back to a name and converting the value. Keys that are not in the
configuration, such as `frameCount`, are dropped. A change whose value is
`None`, meaning the key was deleted, is ignored too. So is a value that
`convert` cannot map, for example an unknown mode string.

Echo suppression still happens in the client, so a client is never told about
its own writes.

Note that cinepi-raw never publishes on `cp_controls`. It writes defaults at
startup without notifying anyone, and only publishes frame data on
`cp_stats`. This callback therefore only fires for other clients of this
project, not for cinepi-raw itself. The menu and the camera are kept in step
by the restorer, see below.

### Preview visibility

`show_preview(visible)` writes `preview_visible` as `1` or `0`. The patched
cinepi-raw hides or shows its live preview on it, see
[ADR 0013](../docs/decisions/0013-jpeg-viewer.md). Capture and stats are not
affected. The key is not a parameter, so it is not in `parameters.yaml`.
Without the patch the key does nothing.

### Recording guard

A parameter marked `live: false` cannot be changed while `is_recording` is
set. `set` raises `RuntimeError` and writes nothing.

```python
camera.set("is_recording", True)
camera.set("sensor_mode", "2028x1520x12")   # raises RuntimeError
camera.set("iso", 1600)                     # fine, iso is live
```

This protects a running take. A mode change writes `cam_init`, which stops
and restarts the camera and would cut the recording short.

The guard sits here rather than in the menu, so a script or a second client
cannot bypass it. If `is_recording` is absent, changes are allowed, which
matters before the first start.

Booleans are written as `1` and `0`, since Redis rejects Python bool values.

## recorder.py

`Recorder` owns the take. It uses `time.monotonic` and `threading.Timer`,
both injectable for tests. State is `idle`, `photo` or `video`. It sets
`is_recording` through `CameraState` and tells listeners after each state
change, outside its lock.

- `start_video()` and `stop_video()` switch `is_recording` and track the
  running time.
- `take_photo()` enters `photo` and waits for the next stats message with a
  positive `framerate`. It notes the time `t0` and the period
  (`1 / framerate`). Half a period later (`PHOTO_START_PERIODS`) it sets
  `is_recording` true. It stops the clip at `t0` plus 1.5 periods
  (`PHOTO_STOP_PERIODS`), so one frame is recorded. Later stats messages
  are ignored.
  If no stats message arrives within 1 s (`stats_timeout`), nothing is
  written, a warning is logged and the state returns to `idle`.
- If the start write fails, the state returns to `idle` and no stop is
  scheduled.
- `photo_recorded` is true once the last photo set `is_recording`. It is
  reset by `take_photo()`. Photo development uses it to skip photos that
  never recorded.
- If the stop write fails, the state becomes `video`, so the next press
  stops the take.
- A call that makes no sense in the current state is ignored. If the camera
  write fails, the error is logged and the state stays.
- A change of `is_recording` by another client is not followed after
  startup.
- If `is_recording` is already set at startup, the state is `video`.

The app passes stats to it first, through
`client.on_stats = fan_out(recorder.handle_stats, restorer.handle_stats)`
in `ui/app.py`. See
[ADR 0007](../docs/decisions/0007-record-trigger.md).

## restorer.py

`Restorer(camera, registry, clock, gap)` sends the stored values to the
camera. `clock` defaults to `time.monotonic` and `gap` to 2 s. The app
feeds it after the recorder, through the same `fan_out` in `ui/app.py`. See
[ADR 0009](../docs/decisions/0009-restore-last-values.md).

- It restores on the first stats message, and again when stats resume after
  more than `gap` seconds of silence, for example after cinepi-raw restarts.
- A restore reads each menu parameter except type `mode` with
  `CameraState.get` and writes it back with `CameraState.set`, so cinepi-raw
  gets a `SET` and a `PUBLISH`.
- Parameters with `live: false`, such as `fps`, go first. cinepi-raw computes
  the exposure from the shutter angle and the current frame rate.
- Missing values are skipped. A value that cannot be read or written is
  logged and skipped, and the rest are still sent.
- `is_recording` is never restored.

At startup cinepi-raw reads `iso`, `fps` (as an integer), `awb`, `cg_rb` and
`shutter_s`, but not `shutter_a`. A restored `white_balance` writes `awb` and
`cg_rb` again. The sensor mode is not restored here.
`scripts/cinepi-start.sh` takes it from Redis.

## Tests

`test_redis_client.py` and `test_camera_state.py` run against a private
`redis-server` that the test session starts on a free port. No test touches
the system Redis on 6379. Each test uses its own channel names and closes
its clients. See [ADR 0008](../docs/decisions/0008-private-test-redis.md).
`test_recorder.py` and `test_restorer.py` need no Redis.

```bash
python3 -m pytest tests/test_redis_client.py tests/test_camera_state.py tests/test_recorder.py tests/test_restorer.py -v
```
