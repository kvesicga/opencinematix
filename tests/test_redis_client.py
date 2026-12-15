import logging
import threading
import time

import pytest

TEST_DB = 15
TIMEOUT = 2.0


class Recorder:
    """Collects callback invocations and lets a test wait for them."""

    def __init__(self):
        self.calls = []
        self.received = threading.Event()

    def __call__(self, key, value):
        self.calls.append((key, value))
        self.received.set()

    def wait(self, timeout = TIMEOUT):
        return self.received.wait(timeout)


@pytest.fixture
def client(redis_db, make_client):
    recorder = Recorder()

    c = make_client(on_change = recorder)
    c.recorder = recorder

    return c


def test_connects_to_given_database(make_client):
    c = make_client(db = TEST_DB)

    assert c.r.connection_pool.connection_kwargs["db"] == TEST_DB


def test_set_stores_value(client, redis_db):
    client.set("iso", 800)

    assert redis_db.get("iso") == "800"


def test_get_returns_stored_value(client, redis_db):
    redis_db.set("fps", "24")

    assert client.get("fps") == "24"


def test_get_returns_none_for_missing_key(client):
    assert client.get("does_not_exist") is None


def test_set_publishes_key_only(redis_db, make_client, channels):
    pubsub = redis_db.pubsub()

    try:
        pubsub.subscribe(channels.controls)
        pubsub.get_message(timeout = TIMEOUT)

        c = make_client()
        c.set("iso", 1600)

        message = pubsub.get_message(timeout = TIMEOUT)
    finally:
        pubsub.close()

    assert message is not None
    assert message["data"] == "iso"


def test_remote_change_triggers_callback(client, redis_db, channels):
    redis_db.set("shutter_a", "180")
    redis_db.publish(channels.controls, "shutter_a")

    assert client.recorder.wait()
    assert client.recorder.calls == [("shutter_a", "180")]


def test_own_write_does_not_trigger_callback(client):
    client.set("iso", 400)

    assert not client.recorder.wait(0.5)
    assert client.recorder.calls == []


def test_echo_suppression_consumes_one_message_only(client, redis_db, channels):
    client.set("iso", 400)
    client.recorder.wait(0.5)

    redis_db.set("iso", "800")
    redis_db.publish(channels.controls, "iso")

    assert client.recorder.wait()
    assert client.recorder.calls == [("iso", "800")]


def test_subscribe_confirmation_is_ignored(client, redis_db, channels):
    redis_db.publish(channels.controls, "fps")

    assert client.recorder.wait()
    assert len(client.recorder.calls) == 1


class StatsRecorder:
    """Collects on_stats payloads and lets a test wait for them."""

    def __init__(self, fail_first = False):
        self.calls = []
        self.fail_first = fail_first
        self.received = threading.Event()

    def __call__(self, stats):
        self.calls.append(stats)
        self.received.set()

        if self.fail_first and len(self.calls) == 1:
            raise RuntimeError("boom")

    def wait(self, timeout = TIMEOUT):
        return self.received.wait(timeout)


@pytest.fixture
def stats_client(redis_db, make_client):
    recorder = Recorder()
    stats = StatsRecorder()

    c = make_client(on_change = recorder, on_stats = stats)
    c.recorder = recorder
    c.stats = stats

    return c


def test_default_stats_channel(make_client, channels):
    c = make_client(channel = channels.controls, stats_channel = "cp_stats")

    assert c.stats_channel == "cp_stats"


def test_stats_channel_is_configurable(stats_client, channels):
    assert stats_client.stats_channel == channels.stats


def test_stats_message_calls_on_stats_with_dict(stats_client, redis_db, channels):
    redis_db.publish(channels.stats, '{"frameCount": 7, "fps": 24.0}')

    assert stats_client.stats.wait()
    assert stats_client.stats.calls == [{"frameCount": 7, "fps": 24.0}]


def test_stats_callback_runs_on_listener_thread(redis_db, make_client, channels):
    thread_names = []
    done = threading.Event()

    def on_stats(stats):
        thread_names.append(threading.current_thread())
        done.set()

    c = make_client(on_stats = on_stats)

    redis_db.publish(channels.stats, '{"frameCount": 1}')

    assert done.wait(TIMEOUT)
    assert thread_names == [c.listener]


def test_stats_message_does_not_call_on_change(stats_client, redis_db, channels):
    redis_db.publish(channels.stats, '{"frameCount": 1}')

    assert stats_client.stats.wait()
    assert not stats_client.recorder.wait(0.3)
    assert stats_client.recorder.calls == []


def test_control_message_does_not_call_on_stats(stats_client, redis_db, channels):
    redis_db.set("iso", "800")
    redis_db.publish(channels.controls, "iso")

    assert stats_client.recorder.wait()
    assert not stats_client.stats.wait(0.3)
    assert stats_client.stats.calls == []


def test_stats_without_on_stats_is_ignored(redis_db, make_client, channels):
    recorder = Recorder()

    make_client(on_change = recorder)

    redis_db.publish(channels.stats, '{"frameCount": 1}')
    redis_db.set("fps", "24")
    redis_db.publish(channels.controls, "fps")

    assert recorder.wait()
    assert recorder.calls == [("fps", "24")]


def test_invalid_json_is_logged_and_dropped(stats_client, redis_db, caplog, channels):
    with caplog.at_level(logging.WARNING):
        redis_db.publish(channels.stats, "not json {")
        redis_db.publish(channels.stats, '{"frameCount": 2}')

        assert stats_client.stats.wait()

    assert stats_client.stats.calls == [{"frameCount": 2}]
    assert any(r.levelno == logging.WARNING for r in caplog.records)


@pytest.mark.parametrize("payload", ["[1, 2]", "5", '"x"', "null", "true"])
def test_non_object_json_is_logged_and_dropped(stats_client, redis_db, caplog, payload, channels):
    with caplog.at_level(logging.WARNING):
        redis_db.publish(channels.stats, payload)
        redis_db.publish(channels.stats, '{"frameCount": 4}')

        assert stats_client.stats.wait()

    assert stats_client.stats.calls == [{"frameCount": 4}]
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_listener_survives_invalid_json(stats_client, redis_db, channels):
    redis_db.publish(channels.stats, "garbage")
    redis_db.publish(channels.stats, '{"frameCount": 3}')

    assert stats_client.stats.wait()
    assert stats_client.stats.calls == [{"frameCount": 3}]
    assert stats_client.listener.is_alive()


def test_own_set_does_not_swallow_stats_message(stats_client, redis_db, channels):
    stats_client.set("frameCount", 1)
    redis_db.publish(channels.stats, "{}")

    assert stats_client.stats.wait()
    assert stats_client.stats.calls == [{}]


def test_stats_message_does_not_consume_local_update(stats_client, redis_db, channels):
    stats_client.set("iso", 400)
    redis_db.publish(channels.stats, '{"iso": 1}')

    assert stats_client.stats.wait()
    assert not stats_client.recorder.wait(0.5)
    assert stats_client.recorder.calls == []
    assert "iso" not in stats_client.local_updates


def test_on_stats_exception_is_logged_and_listener_survives(redis_db, make_client, channels, caplog):
    stats = StatsRecorder(fail_first = True)

    c = make_client(on_stats = stats)

    with caplog.at_level(logging.WARNING):
        redis_db.publish(channels.stats, '{"frameCount": 1}')
        assert stats.wait()
        stats.received.clear()

        redis_db.publish(channels.stats, '{"frameCount": 2}')
        assert stats.wait()

    assert stats.calls == [{"frameCount": 1}, {"frameCount": 2}]
    assert c.listener.is_alive()
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_on_change_exception_is_logged_and_listener_survives(redis_db, make_client, channels, caplog):
    calls = []
    received = threading.Event()

    def on_change(key, value):
        calls.append(key)
        received.set()

        if len(calls) == 1:
            raise RuntimeError("boom")

    stats = StatsRecorder()

    c = make_client(on_change = on_change, on_stats = stats)

    with caplog.at_level(logging.WARNING):
        redis_db.publish(channels.controls, "iso")
        assert received.wait(TIMEOUT)
        received.clear()

        redis_db.publish(channels.controls, "fps")
        assert received.wait(TIMEOUT)

        redis_db.publish(channels.stats, '{"frameCount": 1}')
        assert stats.wait()

    assert calls == ["iso", "fps"]
    assert c.listener.is_alive()
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


@pytest.fixture
def closable_client(redis_db, make_client):
    recorder = Recorder()
    stats = StatsRecorder()

    c = make_client(on_change = recorder, on_stats = stats)
    c.recorder = recorder
    c.stats = stats

    return c


def test_close_stops_listener_thread(closable_client):
    closable_client.close()
    closable_client.listener.join(1.0)

    assert not closable_client.listener.is_alive()


def test_close_stops_control_callbacks(closable_client, redis_db):
    closable_client.close()

    redis_db.set("iso", "800")
    redis_db.publish(closable_client.channel, "iso")

    assert not closable_client.recorder.wait(0.5)
    assert closable_client.recorder.calls == []


def test_close_stops_stats_callbacks(closable_client, redis_db):
    closable_client.close()

    redis_db.publish(closable_client.stats_channel, '{"frameCount": 1}')

    assert not closable_client.stats.wait(0.5)
    assert closable_client.stats.calls == []


def test_close_unsubscribes_both_channels(closable_client, redis_db):
    channels = [closable_client.channel, closable_client.stats_channel]

    for channel in channels:
        assert redis_db.pubsub_numsub(channel) == [(channel, 1)]

    closable_client.close()

    for channel in channels:
        assert redis_db.pubsub_numsub(channel) == [(channel, 0)]


def test_close_twice_does_nothing(closable_client):
    closable_client.close()
    closable_client.close()

    assert not closable_client.listener.is_alive()


def test_close_from_callback_ends_listener(redis_db, make_client):
    holder = []
    done = threading.Event()

    def on_change(key, value):
        holder[0].close()
        done.set()

    c = make_client(on_change = on_change)
    holder.append(c)

    try:
        redis_db.set("iso", "800")
        redis_db.publish(c.channel, "iso")

        assert done.wait(TIMEOUT)

        c.listener.join(1.0)

        assert not c.listener.is_alive()
        assert redis_db.pubsub_numsub(c.channel) == [(c.channel, 0)]
    finally:
        c.close()


def test_client_uses_private_server(redis_server, make_client):
    c = make_client()

    assert redis_server.port != 6379
    assert c.r.connection_pool.connection_kwargs["port"] == redis_server.port
    assert c.r.connection_pool.connection_kwargs["host"] == redis_server.host


def test_close_gives_up_on_stuck_listener_and_warns(redis_db, make_client, channels, monkeypatch, caplog):
    monkeypatch.setattr("control.redis_client.JOIN_TIMEOUT", 0.2)
    entered = threading.Event()
    release = threading.Event()

    def block(key, value):
        entered.set()
        release.wait(TIMEOUT * 5)

    c = make_client(on_change = block)
    redis_db.set("iso", "800")
    redis_db.publish(channels.controls, "iso")
    assert entered.wait(TIMEOUT)

    try:
        with caplog.at_level(logging.WARNING):
            start = time.monotonic()
            c.close()
            elapsed = time.monotonic() - start

        assert elapsed < 1.0
        assert c.listener.is_alive()
        assert any(r.levelno == logging.WARNING for r in caplog.records)
    finally:
        release.set()
        c.listener.join(TIMEOUT)

    assert not c.listener.is_alive()


def test_close_does_not_warn_when_listener_stops(make_client, caplog):
    c = make_client()

    with caplog.at_level(logging.WARNING):
        c.close()

    assert not c.listener.is_alive()
    assert not any(r.levelno >= logging.WARNING for r in caplog.records)
