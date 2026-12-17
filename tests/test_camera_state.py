import logging
import threading
import time

import pytest

from control.camera_state import CameraState
from core.parameters import ParameterRegistry
from core.white_balance import kelvin_to_gains

CONFIG = "config/parameters.yaml"
TIMEOUT = 2.0


class Recorder:
    """Collects callback invocations and lets a test wait for them."""

    def __init__(self):
        self.calls = []
        self.received = threading.Event()

    def __call__(self, parameter, value):
        self.calls.append((parameter, value))
        self.received.set()

    def wait(self, timeout = TIMEOUT):
        return self.received.wait(timeout)


@pytest.fixture
def camera(redis_db, make_client):
    registry = ParameterRegistry(CONFIG)
    client = make_client()

    return CameraState(registry, client)


@pytest.fixture
def watched_camera(redis_db, make_client):
    recorder = Recorder()
    registry = ParameterRegistry(CONFIG)
    client = make_client()

    state = CameraState(registry, client, on_change = recorder)
    state.recorder = recorder

    return state


@pytest.fixture
def other_client(redis_db, make_client):
    registry = ParameterRegistry(CONFIG)
    client = make_client()

    return CameraState(registry, client)


def test_set_writes_to_the_mapped_redis_key(camera, redis_db):
    camera.set("shutter_angle", 180.0)

    assert redis_db.get("shutter_a") == "180.0"


def test_set_rejects_invalid_value(camera):
    with pytest.raises(ValueError):
        camera.set("iso", 6400)


def test_rejected_value_is_not_written(camera, redis_db):
    with pytest.raises(ValueError):
        camera.set("iso", 6400)

    assert redis_db.get("iso") is None


def test_get_returns_converted_value(camera, redis_db):
    redis_db.set("iso", "800")

    assert camera.get("iso") == 800


def test_get_reads_the_mapped_redis_key(camera, redis_db):
    redis_db.set("shutter_a", "180.0")

    assert camera.get("shutter_angle") == 180.0


def test_get_returns_none_for_unset_key(camera):
    assert camera.get("iso") is None


def test_set_then_get_round_trip(camera):
    camera.set("iso", 1600)

    assert camera.get("iso") == 1600


def test_mode_is_written_in_colon_format(camera, redis_db):
    camera.set("sensor_mode", "2028x1520x12")

    assert redis_db.get("mode") == "2028:1520:12:P"


def test_mode_writes_dimensions_separately(camera, redis_db):
    camera.set("sensor_mode", "2028x1520x12")

    assert redis_db.get("width") == "2028"
    assert redis_db.get("height") == "1520"


def test_mode_triggers_camera_reinit(camera, redis_db):
    camera.set("sensor_mode", "2028x1520x12")

    assert redis_db.get("cam_init") is not None


def test_remote_change_reports_parameter_name_and_type(watched_camera, other_client):
    other_client.set("shutter_angle", 90.0)

    assert watched_camera.recorder.wait()
    assert watched_camera.recorder.calls == [("shutter_angle", 90.0)]


def test_remote_int_change_is_converted(watched_camera, other_client):
    other_client.set("iso", 1600)

    assert watched_camera.recorder.wait()
    assert watched_camera.recorder.calls == [("iso", 1600)]


def test_own_write_is_not_reported(watched_camera):
    watched_camera.set("iso", 800)

    assert not watched_camera.recorder.wait(0.5)
    assert watched_camera.recorder.calls == []


def test_unknown_key_is_ignored(watched_camera, redis_db, channels):
    redis_db.set("frameCount", "42")
    redis_db.publish(channels.controls, "frameCount")

    assert not watched_camera.recorder.wait(0.5)
    assert watched_camera.recorder.calls == []


def test_bool_is_written_as_one_or_zero(camera, redis_db):
    camera.set("is_recording", True)
    assert redis_db.get("is_recording") == "1"

    camera.set("is_recording", False)
    assert redis_db.get("is_recording") == "0"


def test_bool_round_trip(camera):
    camera.set("is_recording", True)

    assert camera.get("is_recording") is True


def test_live_parameter_can_change_while_recording(camera, redis_db):
    redis_db.set("is_recording", "1")

    camera.set("iso", 1600)

    assert redis_db.get("iso") == "1600"


def test_static_parameter_is_blocked_while_recording(camera, redis_db):
    redis_db.set("is_recording", "1")

    with pytest.raises(RuntimeError):
        camera.set("sensor_mode", "2028x1520x12")


def test_blocked_parameter_is_not_written(camera, redis_db):
    redis_db.set("is_recording", "1")

    with pytest.raises(RuntimeError):
        camera.set("fps", 50)

    assert redis_db.get("fps") is None


def test_static_parameter_allowed_when_not_recording(camera, redis_db):
    redis_db.set("is_recording", "0")

    camera.set("fps", 50)

    assert redis_db.get("fps") == "50"


def test_static_parameter_allowed_when_key_absent(camera, redis_db):
    camera.set("fps", 50)

    assert redis_db.get("fps") == "50"


def test_deleted_key_is_ignored(watched_camera, redis_db, channels, caplog):
    redis_db.set("iso", "800")

    with caplog.at_level(logging.WARNING):
        redis_db.delete("iso")
        redis_db.publish(channels.controls, "iso")

        assert not watched_camera.recorder.wait(0.5)

    assert watched_camera.recorder.calls == []
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_handle_change_ignores_none_value(watched_camera):
    watched_camera._handle_change("iso", None)

    assert watched_camera.recorder.calls == []


def test_handle_change_ignores_unconvertible_mode(watched_camera):
    watched_camera._handle_change("mode", "999:999:12:P")

    assert watched_camera.recorder.calls == []


def test_remote_unknown_mode_is_not_reported(watched_camera, redis_db, channels):
    redis_db.set("mode", "999:999:12:P")
    redis_db.publish(channels.controls, "mode")

    assert not watched_camera.recorder.wait(0.5)
    assert watched_camera.recorder.calls == []


def test_handle_change_reports_valid_mode(watched_camera):
    watched_camera._handle_change("mode", "2028:1520:12:P")

    assert watched_camera.recorder.calls == [("sensor_mode", "2028x1520x12")]


def test_change_after_deletion_is_still_reported(watched_camera, redis_db, channels):
    redis_db.delete("iso")
    redis_db.publish(channels.controls, "iso")

    redis_db.set("iso", "800")
    redis_db.publish(channels.controls, "iso")

    assert watched_camera.recorder.wait()
    assert watched_camera.recorder.calls == [("iso", 800)]


def _expected_gains(kelvin):
    registry = ParameterRegistry(CONFIG)
    red, blue = kelvin_to_gains(registry.ct_curve, kelvin)

    return f"{red},{blue}"


def _collect_keys(pubsub, count):
    keys = []
    deadline = time.monotonic() + TIMEOUT

    while len(keys) < count and time.monotonic() < deadline:
        message = pubsub.get_message(timeout = 0.1)

        if message and message["type"] == "message":
            keys.append(message["data"])

    return keys


@pytest.fixture
def controls_listener(redis_db, channels):
    pubsub = redis_db.pubsub()
    pubsub.subscribe(channels.controls)
    pubsub.get_message(timeout = TIMEOUT)

    yield pubsub

    pubsub.close()


def test_white_balance_auto_enables_awb(camera, redis_db):
    camera.set("white_balance", "auto")

    assert redis_db.get("awb") == "1"
    assert redis_db.get("wb_user") == "auto"


def test_white_balance_float_kelvin_is_rejected_and_not_written(camera, redis_db):
    with pytest.raises(ValueError):
        camera.set("white_balance", 5600.0)

    assert redis_db.get("wb_user") is None
    assert redis_db.get("awb") is None
    assert redis_db.get("cg_rb") is None


def test_white_balance_auto_leaves_gains_untouched(camera, redis_db):
    camera.set("white_balance", "auto")

    assert redis_db.get("cg_rb") is None


def test_white_balance_kelvin_disables_awb_and_writes_gains(camera, redis_db):
    camera.set("white_balance", 5600)

    assert redis_db.get("awb") == "0"
    assert redis_db.get("cg_rb") == _expected_gains(5600)
    assert redis_db.get("wb_user") == "5600"


def test_white_balance_gains_have_no_spaces(camera, redis_db):
    camera.set("white_balance", 3200)

    gains = redis_db.get("cg_rb")

    assert " " not in gains
    assert len(gains.split(",")) == 2


def test_white_balance_kelvin_publishes_in_order(camera, controls_listener):
    camera.set("white_balance", 5600)

    assert _collect_keys(controls_listener, 3) == ["awb", "cg_rb", "wb_user"]


def test_white_balance_auto_publishes_in_order(camera, controls_listener):
    camera.set("white_balance", "auto")

    assert _collect_keys(controls_listener, 2) == ["awb", "wb_user"]


def test_white_balance_round_trip_kelvin(camera):
    camera.set("white_balance", 5600)

    assert camera.get("white_balance") == 5600
    assert isinstance(camera.get("white_balance"), int)


def test_white_balance_round_trip_auto(camera):
    camera.set("white_balance", "auto")

    assert camera.get("white_balance") == "auto"


@pytest.mark.parametrize("value", [5500, "daylight"])
def test_invalid_white_balance_raises_and_writes_nothing(camera, redis_db, value):
    with pytest.raises(ValueError):
        camera.set("white_balance", value)

    assert redis_db.get("awb") is None
    assert redis_db.get("cg_rb") is None
    assert redis_db.get("wb_user") is None


def test_remote_white_balance_change_is_reported(watched_camera, other_client):
    other_client.set("white_balance", 5600)

    assert watched_camera.recorder.wait()
    assert ("white_balance", 5600) in watched_camera.recorder.calls


@pytest.mark.parametrize("key, value", [("awb", 0), ("cg_rb", "3.0,1.5")])
def test_remote_awb_or_gains_alone_are_not_reported(watched_camera, other_client, key, value):
    other_client.client.set(key, value)

    assert not watched_camera.recorder.wait(0.5)
    assert watched_camera.recorder.calls == []


@pytest.mark.parametrize("visible, expected", [(True, "1"), (False, "0")])
def test_show_preview_writes_the_preview_key(camera, redis_db, visible, expected):
    camera.show_preview(visible)

    assert redis_db.get("preview_visible") == expected


def test_show_preview_can_flip_back_and_forth(camera, redis_db):
    camera.show_preview(False)
    camera.show_preview(True)

    assert redis_db.get("preview_visible") == "1"


def test_show_preview_publishes_on_the_controls_channel(camera, controls_listener):
    camera.show_preview(False)

    assert _collect_keys(controls_listener, 1) == ["preview_visible"]


def test_show_preview_is_not_blocked_while_recording(camera, redis_db):
    redis_db.set("is_recording", "1")

    camera.show_preview(False)

    assert redis_db.get("preview_visible") == "0"


def test_show_preview_goes_through_the_client_set():
    calls = []

    class Client:
        def set(self, key, value):
            calls.append((key, value))

    CameraState(None, Client()).show_preview(True)

    assert calls == [("preview_visible", 1)]


def test_show_preview_false_sends_zero_through_the_client():
    calls = []

    class Client:
        def set(self, key, value):
            calls.append((key, value))

    CameraState(None, Client()).show_preview(False)

    assert calls == [("preview_visible", 0)]


def test_mode_is_read_back_as_mode_key(camera):
    camera.set("sensor_mode", "2028x1520x12")

    assert camera.get("sensor_mode") == "2028x1520x12"
