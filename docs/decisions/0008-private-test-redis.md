# 0008: A private Redis server for the tests

Status: accepted, 2026-12-15

## Context

`tests/test_redis_client.py` and `tests/test_camera_state.py` use database
15 of the system Redis on port 6379. They flush it before and after each
test and use fixed channel names. Pub/sub channels are global to a server,
not to a database.

Two test runs at the same time flush each other's data and receive each
other's messages. The app also uses the system Redis. Redis tests failed
when subagents ran the suite in parallel.

`RedisClient` starts a listener thread that blocks in `pubsub.listen()` and
cannot be stopped. Every test leaves one running, still subscribed to its
channels.

## Options

**Keep the system Redis, use a random database and unique channels.**
Only 16 databases exist, so collisions stay possible. A test that flushes
still runs on the server the app uses.

**A private `redis-server` per test session.** `/usr/bin/redis-server`
7.0.15 is installed with the system Redis. A server starts in a few
milliseconds. No other process knows its port.

**A fake Redis library.** No server process. It adds a dependency and does
not test the real pub/sub behaviour that the echo suppression relies on.

## Decision

A private `redis-server` per test session.

- `tests/conftest.py` starts `/usr/bin/redis-server` once per session on
  `127.0.0.1` and a free port, with `--save ""` and `--appendonly no`. Its
  working directory is a temporary directory of the session. The fixture
  waits until the server answers `PING` and stops it at the end of the
  session.
- If another process takes the port before the server binds it, the
  fixture retries with a new port.
- If the binary is missing, the Redis tests are skipped with that reason.
- Each test gets a flushed database, unique names for both the controls
  and the stats channel, and a factory that builds `RedisClient` objects
  for the private server. The factory closes every client it built when the
  test ends.
- No test connects to port 6379.

`RedisClient.close()` stops the client:

- The listener polls `get_message` with a short timeout and checks a stop
  event, so it never blocks for long in a read.
- `close()` sets the event, joins the listener thread, unsubscribes both
  channels and closes the pubsub and the connection pool.
- A second call does nothing. A call from inside a callback does not join
  its own thread.

`CameraState` ignores a change whose value is `None`. The key was deleted,
and there is nothing to convert.

## Consequences

Test runs no longer share state with each other or with the app. Data in
the system Redis is never flushed by a test.

The Redis tests need the `redis-server` binary, not a running service.

The listener reacts to `close()` within one poll interval. Message delivery
is unchanged, since `get_message` returns as soon as a message arrives.
