import pytest

from core.parameters import ParameterRegistry

CONFIG = "config/parameters.yaml"


@pytest.fixture
def registry():
    return ParameterRegistry(CONFIG)


def test_loads_all_parameters(registry):
    assert len(registry.parameters) == 6


def test_loads_sensor_modes(registry):
    assert len(registry.modes) == 7
    assert registry.default_mode == "2028x1080x12"


def test_resolves_name_to_redis_key(registry):
    assert registry.redis_key("shutter_angle") == "shutter_a"
    assert registry.redis_key("iso") == "iso"


def test_unknown_name_raises(registry):
    with pytest.raises(KeyError):
        registry.redis_key("does_not_exist")


def test_accepts_value_from_list(registry):
    assert registry.is_valid("iso", 800)
    assert registry.is_valid("shutter_angle", 180.0)


def test_rejects_value_outside_list(registry):
    assert not registry.is_valid("iso", 6400)
    assert not registry.is_valid("shutter_angle", 200.0)


def test_white_balance_uses_own_redis_key(registry):
    assert registry.redis_key("white_balance") == "wb_user"


def test_white_balance_accepts_auto(registry):
    assert registry.is_valid("white_balance", "auto")


@pytest.mark.parametrize("kelvin", [2800, 3200, 4300, 5000, 5600, 6500, 7500])
def test_white_balance_accepts_listed_kelvin(registry, kelvin):
    assert registry.is_valid("white_balance", kelvin)


@pytest.mark.parametrize("value", [5500, "AUTO", "daylight", 1, None, True, 5600.0, 2800.0])
def test_white_balance_rejects_other_values(registry, value):
    assert not registry.is_valid("white_balance", value)


def test_validates_mode_against_sensor(registry):
    assert registry.is_valid("sensor_mode", "2028x1080x12")
    assert not registry.is_valid("sensor_mode", "8000x4000x12")


def test_converts_text_to_int(registry):
    assert registry.convert("iso", "800") == 800


def test_converts_text_to_float(registry):
    assert registry.convert("shutter_angle", "180.0") == 180.0


def test_converts_white_balance_auto_stays_text(registry):
    assert registry.convert("white_balance", "auto") == "auto"


def test_converts_white_balance_kelvin_to_int(registry):
    value = registry.convert("white_balance", "5600")

    assert value == 5600
    assert type(value) is int


def test_converts_text_to_bool(registry):
    assert registry.convert("is_recording", "1") is True
    assert registry.convert("is_recording", "0") is False


def test_mode_stays_text(registry):
    assert registry.convert("sensor_mode", "2028x1080x12") == "2028x1080x12"


def test_resolves_redis_key_back_to_name(registry):
    assert registry.parameter_name("shutter_a") == "shutter_angle"
    assert registry.parameter_name("iso") == "iso"


def test_white_balance_key_resolves_back_to_name(registry):
    assert registry.parameter_name("wb_user") == "white_balance"


def test_old_awb_key_is_no_longer_known(registry):
    assert registry.parameter_name("awb") is None


def test_unknown_redis_key_returns_none(registry):
    assert registry.parameter_name("frameCount") is None


def test_unknown_type_raises(registry):
    registry.parameters["broken"] = {"key": "broken", "type": "itn"}

    with pytest.raises(ValueError):
        registry.convert("broken", "1")


def test_needs_confirm_true_for_sensor_mode(registry):
    assert registry.needs_confirm("sensor_mode") is True


def test_needs_confirm_false_by_default(registry):
    assert registry.needs_confirm("iso") is False


IMX477_CT_CURVE = [
    2360.0, 0.6009, 0.3093,
    2848.0, 0.5071, 0.4,
    2903.0, 0.4905, 0.4392,
    3628.0, 0.4261, 0.5564,
    3643.0, 0.4228, 0.5623,
    4660.0, 0.3529, 0.68,
    5579.0, 0.3227, 0.7,
    6125.0, 0.3129, 0.71,
    6671.0, 0.3065, 0.72,
    7217.0, 0.3014, 0.73,
    7763.0, 0.295, 0.74,
    9505.0, 0.2524, 0.7856,
]


def test_loads_ct_curve_from_sensor(registry):
    assert registry.ct_curve == IMX477_CT_CURVE


def test_ct_curve_is_whole_triples(registry):
    assert len(registry.ct_curve) % 3 == 0


def test_ct_curve_temperatures_strictly_increase(registry):
    temperatures = registry.ct_curve[::3]
    assert all(a < b for a, b in zip(temperatures, temperatures[1:]))
