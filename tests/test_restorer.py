import logging

import pytest
import yaml

from control.restorer import Restorer
from core.parameters import ParameterRegistry

GAP = 2.0


class FakeCamera:
    def __init__(self, values = None):
        self.values = values if values is not None else {}
        self.get_errors = {}
        self.set_errors = {}
        self.sets = []

    def get(self, parameter):
        if parameter in self.get_errors:
            raise self.get_errors[parameter]
        return self.values.get(parameter)

    def set(self, parameter, value):
        if parameter in self.set_errors:
            raise self.set_errors[parameter]
        self.sets.append((parameter, value))


class FakeClock:
    def __init__(self, now = 100.0):
        self.now = now

    def __call__(self):
        return self.now


REAL_VALUES = {
    "iso": 800,
    "shutter_angle": 172.8,
    "fps": 23.976,
    "white_balance": 5,
    "sensor_mode": "2028x1080x12",
    "is_recording": False,
}


@pytest.fixture
def registry():
    return ParameterRegistry("config/parameters.yaml")


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def camera():
    return FakeCamera(dict(REAL_VALUES))


@pytest.fixture
def restorer(camera, registry, clock):
    return Restorer(camera, registry, clock = clock, gap = GAP)


def names(camera):
    return [name for name, _ in camera.sets]


def make_registry(tmp_path, parameters):
    (tmp_path / "sensors").mkdir()
    (tmp_path / "sensors" / "test.yaml").write_text(yaml.safe_dump({
        "sensor": "test",
        "packing": "P",
        "default_mode": "m",
        "modes": {"m": {"width": 1, "height": 1, "bit_depth": 12, "max_fps": 30}},
    }))
    path = tmp_path / "parameters.yaml"
    path.write_text(yaml.safe_dump({"sensor": "test", "parameters": parameters}, sort_keys = False))
    return ParameterRegistry(path)


def test_first_message_restores(restorer, camera):
    restorer.handle_stats({"fps": 24})

    assert len(camera.sets) == 4


def test_messages_within_gap_do_not_restore_again(restorer, camera, clock):
    restorer.handle_stats({})
    camera.sets.clear()

    clock.now += 0.5
    restorer.handle_stats({})
    clock.now += 1.0
    restorer.handle_stats({})

    assert camera.sets == []


def test_message_after_longer_silence_restores_again(restorer, camera, clock):
    restorer.handle_stats({})
    camera.sets.clear()

    clock.now += GAP + 0.1
    restorer.handle_stats({})

    assert len(camera.sets) == 4


def test_message_after_exactly_gap_does_not_restore(restorer, camera, clock):
    restorer.handle_stats({})
    camera.sets.clear()

    clock.now += GAP
    restorer.handle_stats({})

    assert camera.sets == []


def test_silence_is_measured_from_previous_message(restorer, camera, clock):
    restorer.handle_stats({})
    camera.sets.clear()

    for _ in range(10):
        clock.now += 1.0
        restorer.handle_stats({})

    assert camera.sets == []


def test_restore_after_silence_only_once_then_quiet(restorer, camera, clock):
    restorer.handle_stats({})
    clock.now += 10.0
    restorer.handle_stats({})
    camera.sets.clear()

    clock.now += 0.5
    restorer.handle_stats({})

    assert camera.sets == []


def test_restored_parameters_exclude_mode_and_recording(restorer, camera):
    restorer.handle_stats({})

    assert sorted(names(camera)) == ["fps", "iso", "shutter_angle", "white_balance"]
    assert "sensor_mode" not in names(camera)
    assert "is_recording" not in names(camera)


def test_non_live_parameters_come_first_in_file_order(restorer, camera):
    restorer.handle_stats({})

    assert names(camera) == ["fps", "iso", "shutter_angle", "white_balance"]


def test_order_with_custom_registry_groups_by_live(tmp_path, clock):
    registry = make_registry(tmp_path, {
        "a": {"key": "a", "type": "int", "values": [1, 2], "live": True},
        "b": {"key": "b", "type": "int", "values": [1, 2], "live": False},
        "c": {"key": "c", "type": "int", "values": [1, 2], "live": True},
        "d": {"key": "d", "type": "int", "values": [1, 2], "live": False},
    })
    camera = FakeCamera({"a": 1, "b": 2, "c": 1, "d": 2})

    Restorer(camera, registry, clock = clock, gap = GAP).handle_stats({})

    assert names(camera) == ["b", "d", "a", "c"]


def test_custom_registry_skips_hidden_and_mode_parameters(tmp_path, clock):
    registry = make_registry(tmp_path, {
        "a": {"key": "a", "type": "int", "values": [1, 2], "live": True},
        "hidden": {"key": "hidden", "type": "int", "values": [1, 2], "live": True, "menu": False},
        "m": {"key": "mode", "type": "mode", "live": False},
    })
    camera = FakeCamera({"a": 1, "hidden": 1, "m": "m"})

    Restorer(camera, registry, clock = clock, gap = GAP).handle_stats({})

    assert names(camera) == ["a"]


def test_values_are_passed_through_unchanged(restorer, camera):
    restorer.handle_stats({})

    assert dict(camera.sets) == {
        "iso": 800,
        "shutter_angle": 172.8,
        "fps": 23.976,
        "white_balance": 5,
    }


def test_value_returned_by_get_is_the_same_object(registry, clock):
    value = object()
    camera = FakeCamera({"iso": value})

    Restorer(camera, registry, clock = clock, gap = GAP).handle_stats({})

    assert camera.sets == [("iso", value)]
    assert camera.sets[0][1] is value


def test_missing_value_is_skipped(restorer, camera):
    camera.values["fps"] = None

    restorer.handle_stats({})

    assert names(camera) == ["iso", "shutter_angle", "white_balance"]


def test_all_values_missing_sets_nothing(registry, clock):
    camera = FakeCamera({})

    Restorer(camera, registry, clock = clock, gap = GAP).handle_stats({})

    assert camera.sets == []


def test_falsy_value_is_not_treated_as_missing(registry, clock):
    camera = FakeCamera({"white_balance": 0})

    Restorer(camera, registry, clock = clock, gap = GAP).handle_stats({})

    assert camera.sets == [("white_balance", 0)]


def test_get_error_is_logged_and_skipped(restorer, camera, caplog):
    camera.get_errors["fps"] = ValueError("bad stored value")

    with caplog.at_level(logging.WARNING):
        restorer.handle_stats({})

    assert names(camera) == ["iso", "shutter_angle", "white_balance"]
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


@pytest.mark.parametrize("error", [
    ValueError("invalid"),
    RuntimeError("recording"),
    OSError("redis down"),
])
def test_set_error_is_logged_and_others_still_set(restorer, camera, caplog, error):
    camera.set_errors["iso"] = error

    with caplog.at_level(logging.WARNING):
        restorer.handle_stats({})

    assert names(camera) == ["fps", "shutter_angle", "white_balance"]
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_first_parameter_failing_does_not_stop_the_rest(restorer, camera):
    camera.set_errors["fps"] = RuntimeError("recording")

    restorer.handle_stats({})

    assert names(camera) == ["iso", "shutter_angle", "white_balance"]


def test_last_parameter_failing_keeps_earlier_ones(restorer, camera):
    camera.set_errors["white_balance"] = OSError("redis down")

    restorer.handle_stats({})

    assert names(camera) == ["fps", "iso", "shutter_angle"]


def test_all_errors_do_not_raise(restorer, camera, caplog):
    for parameter in ("iso", "shutter_angle", "fps", "white_balance"):
        camera.get_errors[parameter] = OSError("redis down")

    with caplog.at_level(logging.WARNING):
        restorer.handle_stats({})

    assert camera.sets == []
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) >= 4


def test_failed_restore_does_not_block_next_one_after_silence(restorer, camera, clock):
    camera.set_errors["iso"] = RuntimeError("recording")
    restorer.handle_stats({})
    camera.set_errors.clear()
    camera.sets.clear()

    clock.now += GAP + 1.0
    restorer.handle_stats({})

    assert names(camera) == ["fps", "iso", "shutter_angle", "white_balance"]


def test_stats_content_does_not_matter(registry, clock):
    first = FakeCamera(dict(REAL_VALUES))
    second = FakeCamera(dict(REAL_VALUES))

    Restorer(first, registry, clock = clock, gap = GAP).handle_stats({})
    Restorer(second, registry, clock = clock, gap = GAP).handle_stats({"frame": 7, "fps": 1.5})

    assert first.sets == second.sets


def test_default_gap_is_two_seconds(camera, registry, clock):
    restorer = Restorer(camera, registry, clock = clock)
    restorer.handle_stats({})
    camera.sets.clear()

    clock.now += 2.0
    restorer.handle_stats({})
    assert camera.sets == []

    clock.now += 2.1
    restorer.handle_stats({})
    assert len(camera.sets) == 4


def test_default_clock_is_monotonic(camera, registry):
    restorer = Restorer(camera, registry)

    restorer.handle_stats({})
    restorer.handle_stats({})

    assert len(camera.sets) == 4


def test_preset_is_restored_with_its_id(restorer, camera):
    camera.values["preset"] = "vista_100"
    restorer.handle_stats({})

    assert ("preset", "vista_100") in camera.sets


def test_noise_filter_is_restored_like_other_menu_values(restorer, camera):
    camera.values["noise_filter"] = "on"
    restorer.handle_stats({})

    assert ("noise_filter", "on") in camera.sets
