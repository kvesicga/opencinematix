# tests

Tests that run without camera hardware.

The parameter model, the Redis client and all HAL logic must be testable on a
development machine against a local Redis and mock devices. Only the camera
path itself needs a Pi.

If a test needs real hardware to exercise HAL logic, the layering has leaked.

```bash
python3 -m pytest
```

Run it from the repo root. One file:
`python3 -m pytest tests/test_recorder.py -v`.

The tests of `RedisClient` and `CameraState` need the `redis-server` binary,
not a running service. They are skipped if it is missing. Each session starts
a private server on `127.0.0.1` and a free port, without persistence, and
stops it at the end. Each test uses unique channel names and closes its
clients, so parallel runs and a running app do not interfere. See
[ADR 0008](../docs/decisions/0008-private-test-redis.md).

`conftest.py` provides the fixtures: `redis_server` (session), `redis_db`
(flushed connection), `channels` (unique channel names) and `make_client`
(client factory that closes every client at teardown).

`test_cinepi_start.py` runs `scripts/cinepi-start.sh` with stub executables
for `cinepi-raw` and `redis-cli`. It needs no camera and no Redis.

`test_post_styles.py`, `test_post_chroma.py`, `test_post_clips.py`, `test_post_developer.py`,
`test_post_queue.py` and `test_post_coordinator.py` cover `post/` with fake
processes, clocks and recorders. They need no darktable and no Redis.
`test_parameters.py` and `test_menu_controller.py` cover the `preset` and `choice` types,
`test_app.py` the `DEV n` row and the queue wiring in `main`.

`test_console_mode.py` covers `scripts/console-mode.py` without root.

`test_install.py` runs `scripts/install.sh` with stub commands and temporary
directories set through its env overrides. `test_system_config.py` covers
`scripts/system_config.py` on temporary files. Neither touches the system.

`test_viewer.py` and `test_framebuffer.py` cover the viewer and the
framebuffer driver with fake surfaces and temporary files.
`test_app.py` also covers the viewer wiring and `test_record_trigger.py` the
`held` property.

`tests/data/` holds recorded EC11 turns for `test_quadrature.py`.
