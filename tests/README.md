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

The tests of `RedisClient` and `CameraState` need a Redis server on
`127.0.0.1:6379`. They use database 15 and flush it. Pub/sub channels are
global, so they also use their own channel names.

`tests/data/` holds recorded EC11 turns for `test_quadrature.py`.
