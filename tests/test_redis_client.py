import logging
import threading
import uuid

import pytest
import redis

from control.redis_client import RedisClient

TEST_DB = 15
TEST_CHANNEL = "test_controls"
TIMEOUT = 2.0


@pytest.fixture
def clean_db():
    r = redis.Redis(db = TEST_DB, decode_responses = True)

    r.flushdb()
    yield r
    r.flushdb()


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
def client(clean_db):
    recorder = Recorder()

    c = RedisClient(db = TEST_DB, channel = TEST_CHANNEL, on_change = recorder)
    c.recorder = recorder

    return c


def test_connects_to_given_database():
    c = RedisClient(db = TEST_DB)

    assert c.r.connection_pool.connection_kwargs["db"] == TEST_DB


def test_set_stores_value(client, clean_db):
    client.set("iso", 800)

    assert clean_db.get("iso") == "800"


def test_get_returns_stored_value(client, clean_db):
    clean_db.set("fps", "24")

    assert client.get("fps") == "24"


def test_get_returns_none_for_missing_key(client):
    assert client.get("does_not_exist") is None


def test_set_publishes_key_only(clean_db):
    listener = redis.Redis(db = TEST_DB, decode_responses = True)
    pubsub = listener.pubsub()

    pubsub.subscribe(TEST_CHANNEL)
    pubsub.get_message(timeout = TIMEOUT)

    c = RedisClient(db = TEST_DB, channel = TEST_CHANNEL)
    c.set("iso", 1600)

    message = pubsub.get_message(timeout = TIMEOUT)

    assert message is not None
    assert message["data"] == "iso"


def test_remote_change_triggers_callback(client, clean_db):
    clean_db.set("shutter_a", "180")
    clean_db.publish(TEST_CHANNEL, "shutter_a")

    assert client.recorder.wait()
    assert client.recorder.calls == [("shutter_a", "180")]


def test_own_write_does_not_trigger_callback(client):
    client.set("iso", 400)

    assert not client.recorder.wait(0.5)
    assert client.recorder.calls == []


def test_echo_suppression_consumes_one_message_only(client, clean_db):
    client.set("iso", 400)
    client.recorder.wait(0.5)

    clean_db.set("iso", "800")
    clean_db.publish(TEST_CHANNEL, "iso")

    assert client.recorder.wait()
    assert client.recorder.calls == [("iso", "800")]


def test_subscribe_confirmation_is_ignored(client, clean_db):
    clean_db.publish(TEST_CHANNEL, "fps")

    assert client.recorder.wait()
    assert len(client.recorder.calls) == 1


TEST_STATS_CHANNEL = "test_stats"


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
def stats_client(clean_db):
    recorder = Recorder()
    stats = StatsRecorder()

    c = RedisClient(db = TEST_DB,
                    channel = TEST_CHANNEL,
                    on_change = recorder,
                    stats_channel = TEST_STATS_CHANNEL,
                    on_stats = stats)
    c.recorder = recorder
    c.stats = stats

    return c


def test_default_stats_channel():
    c = RedisClient(db = TEST_DB, channel = TEST_CHANNEL)

    assert c.stats_channel == "cp_stats"


def test_stats_channel_is_configurable(stats_client):
    assert stats_client.stats_channel == TEST_STATS_CHANNEL


def test_stats_message_calls_on_stats_with_dict(stats_client, clean_db):
    clean_db.publish(TEST_STATS_CHANNEL, '{"frameCount": 7, "fps": 24.0}')

    assert stats_client.stats.wait()
    assert stats_client.stats.calls == [{"frameCount": 7, "fps": 24.0}]


def test_stats_callback_runs_on_listener_thread(clean_db):
    thread_names = []
    done = threading.Event()

    def on_stats(stats):
        thread_names.append(threading.current_thread())
        done.set()

    c = RedisClient(db = TEST_DB,
                    channel = TEST_CHANNEL,
                    stats_channel = TEST_STATS_CHANNEL,
                    on_stats = on_stats)

    clean_db.publish(TEST_STATS_CHANNEL, '{"frameCount": 1}')

    assert done.wait(TIMEOUT)
    assert thread_names == [c.listener]


def test_stats_message_does_not_call_on_change(stats_client, clean_db):
    clean_db.publish(TEST_STATS_CHANNEL, '{"frameCount": 1}')

    assert stats_client.stats.wait()
    assert not stats_client.recorder.wait(0.3)
    assert stats_client.recorder.calls == []


def test_control_message_does_not_call_on_stats(stats_client, clean_db):
    clean_db.set("iso", "800")
    clean_db.publish(TEST_CHANNEL, "iso")

    assert stats_client.recorder.wait()
    assert not stats_client.stats.wait(0.3)
    assert stats_client.stats.calls == []


def test_stats_without_on_stats_is_ignored(clean_db):
    recorder = Recorder()

    RedisClient(db = TEST_DB,
                channel = TEST_CHANNEL,
                on_change = recorder,
                stats_channel = TEST_STATS_CHANNEL)

    clean_db.publish(TEST_STATS_CHANNEL, '{"frameCount": 1}')
    clean_db.set("fps", "24")
    clean_db.publish(TEST_CHANNEL, "fps")

    assert recorder.wait()
    assert recorder.calls == [("fps", "24")]


def test_invalid_json_is_logged_and_dropped(stats_client, clean_db, caplog):
    with caplog.at_level(logging.WARNING):
        clean_db.publish(TEST_STATS_CHANNEL, "not json {")
        clean_db.publish(TEST_STATS_CHANNEL, '{"frameCount": 2}')

        assert stats_client.stats.wait()

    assert stats_client.stats.calls == [{"frameCount": 2}]
    assert any(r.levelno == logging.WARNING for r in caplog.records)


@pytest.mark.parametrize("payload", ["[1, 2]", "5", '"x"', "null", "true"])
def test_non_object_json_is_logged_and_dropped(stats_client, clean_db, caplog, payload):
    with caplog.at_level(logging.WARNING):
        clean_db.publish(TEST_STATS_CHANNEL, payload)
        clean_db.publish(TEST_STATS_CHANNEL, '{"frameCount": 4}')

        assert stats_client.stats.wait()

    assert stats_client.stats.calls == [{"frameCount": 4}]
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_listener_survives_invalid_json(stats_client, clean_db):
    clean_db.publish(TEST_STATS_CHANNEL, "garbage")
    clean_db.publish(TEST_STATS_CHANNEL, '{"frameCount": 3}')

    assert stats_client.stats.wait()
    assert stats_client.stats.calls == [{"frameCount": 3}]
    assert stats_client.listener.is_alive()


def test_own_set_does_not_swallow_stats_message(stats_client, clean_db):
    stats_client.set("frameCount", 1)
    clean_db.publish(TEST_STATS_CHANNEL, "{}")

    assert stats_client.stats.wait()
    assert stats_client.stats.calls == [{}]


def test_stats_message_does_not_consume_local_update(stats_client, clean_db):
    stats_client.set("iso", 400)
    clean_db.publish(TEST_STATS_CHANNEL, '{"iso": 1}')

    assert stats_client.stats.wait()
    assert not stats_client.recorder.wait(0.5)
    assert stats_client.recorder.calls == []
    assert "iso" not in stats_client.local_updates


def test_on_stats_exception_is_logged_and_listener_survives(clean_db, caplog):
    stats = StatsRecorder(fail_first = True)

    c = RedisClient(db = TEST_DB,
                    channel = TEST_CHANNEL,
                    stats_channel = TEST_STATS_CHANNEL,
                    on_stats = stats)

    with caplog.at_level(logging.WARNING):
        clean_db.publish(TEST_STATS_CHANNEL, '{"frameCount": 1}')
        assert stats.wait()
        stats.received.clear()

        clean_db.publish(TEST_STATS_CHANNEL, '{"frameCount": 2}')
        assert stats.wait()

    assert stats.calls == [{"frameCount": 1}, {"frameCount": 2}]
    assert c.listener.is_alive()
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_on_change_exception_is_logged_and_listener_survives(clean_db, caplog):
    calls = []
    received = threading.Event()

    def on_change(key, value):
        calls.append(key)
        received.set()

        if len(calls) == 1:
            raise RuntimeError("boom")

    stats = StatsRecorder()

    c = RedisClient(db = TEST_DB,
                    channel = TEST_CHANNEL,
                    on_change = on_change,
                    stats_channel = TEST_STATS_CHANNEL,
                    on_stats = stats)

    with caplog.at_level(logging.WARNING):
        clean_db.publish(TEST_CHANNEL, "iso")
        assert received.wait(TIMEOUT)
        received.clear()

        clean_db.publish(TEST_CHANNEL, "fps")
        assert received.wait(TIMEOUT)

        clean_db.publish(TEST_STATS_CHANNEL, '{"frameCount": 1}')
        assert stats.wait()

    assert calls == ["iso", "fps"]
    assert c.listener.is_alive()
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


@pytest.fixture
def closable_client(clean_db):
    suffix = uuid.uuid4().hex
    recorder = Recorder()
    stats = StatsRecorder()

    c = RedisClient(db = TEST_DB,
                    channel = f"{TEST_CHANNEL}_{suffix}",
                    on_change = recorder,
                    stats_channel = f"{TEST_STATS_CHANNEL}_{suffix}",
                    on_stats = stats)
    c.recorder = recorder
    c.stats = stats

    yield c

    c.close()


def test_close_stops_listener_thread(closable_client):
    closable_client.close()
    closable_client.listener.join(1.0)

    assert not closable_client.listener.is_alive()


def test_close_stops_control_callbacks(closable_client, clean_db):
    closable_client.close()

    clean_db.set("iso", "800")
    clean_db.publish(closable_client.channel, "iso")

    assert not closable_client.recorder.wait(0.5)
    assert closable_client.recorder.calls == []


def test_close_stops_stats_callbacks(closable_client, clean_db):
    closable_client.close()

    clean_db.publish(closable_client.stats_channel, '{"frameCount": 1}')

    assert not closable_client.stats.wait(0.5)
    assert closable_client.stats.calls == []


def test_close_unsubscribes_both_channels(closable_client, clean_db):
    channels = [closable_client.channel, closable_client.stats_channel]

    for channel in channels:
        assert clean_db.pubsub_numsub(channel) == [(channel, 1)]

    closable_client.close()

    for channel in channels:
        assert clean_db.pubsub_numsub(channel) == [(channel, 0)]


def test_close_twice_does_nothing(closable_client):
    closable_client.close()
    closable_client.close()

    assert not closable_client.listener.is_alive()


def test_close_from_callback_ends_listener(clean_db):
    suffix = uuid.uuid4().hex
    holder = []
    done = threading.Event()

    def on_change(key, value):
        holder[0].close()
        done.set()

    c = RedisClient(db = TEST_DB,
                    channel = f"{TEST_CHANNEL}_{suffix}",
                    on_change = on_change,
                    stats_channel = f"{TEST_STATS_CHANNEL}_{suffix}")
    holder.append(c)

    try:
        clean_db.set("iso", "800")
        clean_db.publish(c.channel, "iso")

        assert done.wait(TIMEOUT)

        c.listener.join(1.0)

        assert not c.listener.is_alive()
        assert clean_db.pubsub_numsub(c.channel) == [(c.channel, 0)]
    finally:
        c.close()
