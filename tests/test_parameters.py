import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

from core.parameters import ParameterRegistry

CONFIG = "config/parameters.yaml"


@pytest.fixture
def registry():
    return ParameterRegistry(CONFIG)


def test_loads_all_parameters(registry):
    assert len(registry.parameters) == 7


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


LOOKS_CONFIG = "config/looks.yaml"
STYLES = "post/styles/t3mujinpack"

SENSOR = {
    "sensor": "test",
    "packing": "P",
    "default_mode": "m",
    "modes": {"m": {"width": 1, "height": 1, "bit_depth": 12, "max_fps": 30}},
}


def write_config(folder, parameters, looks = None):
    (folder / "sensors").mkdir()
    (folder / "sensors" / "test.yaml").write_text(yaml.safe_dump(SENSOR))
    path = folder / "parameters.yaml"
    path.write_text(yaml.safe_dump({"sensor": "test", "parameters": parameters}, sort_keys = False))
    if looks is not None:
        (folder / "looks.yaml").write_text(looks)
    return path


LOOK_PARAMETER = {"key": "look", "type": "look", "default": "standard", "live": True, "label": "LOOK"}
ISO_PARAMETER = {"key": "iso", "type": "int", "values": [100, 200], "label": "ISO"}

TMP_LOOKS = """
looks:
  - {id: "off", label: "OFF"}
  - {id: standard, label: STANDARD}
  - {id: zed, label: "ZED", style: "pack|Zed"}
  - {id: alpha, label: "ALPHA", style: "pack|Alpha"}
"""


@pytest.fixture
def tmp_look_registry(tmp_path):
    path = write_config(tmp_path, {"iso": ISO_PARAMETER, "look": LOOK_PARAMETER}, TMP_LOOKS)
    return ParameterRegistry(path)


def test_look_parameter_definition(registry):
    definition = registry.parameters["look"]

    assert definition["key"] == "look"
    assert definition["type"] == "look"
    assert definition["default"] == "standard"
    assert definition["live"] is True
    assert definition["label"] == "LOOK"
    assert definition.get("menu", True)


def test_look_sits_between_white_balance_and_sensor_mode(registry):
    names = list(registry.parameters)

    assert names.index("look") == names.index("white_balance") + 1
    assert names.index("sensor_mode") == names.index("look") + 1


def test_look_resolves_redis_key_and_back(registry):
    assert registry.redis_key("look") == "look"
    assert registry.parameter_name("look") == "look"


def test_look_does_not_need_confirm(registry):
    assert registry.needs_confirm("look") is False


def test_real_registry_loads_looks(registry):
    assert len(registry.looks) == 55
    assert list(registry.looks)[:2] == ["off", "standard"]


def test_looks_off_id_is_string(registry):
    assert "off" in registry.looks
    assert False not in registry.looks


def test_looks_entries_have_label_and_style(registry):
    assert registry.looks["off"] == {"label": "OFF", "style": None}
    assert registry.looks["standard"] == {"label": "STANDARD", "style": None}
    assert registry.looks["vista_100"]["label"] == "VISTA 100"
    assert registry.looks["vista_100"]["style"] == "t3mujinpack - Color Negative|Agfa Vista 100"


def test_looks_keep_file_order(registry):
    with open(LOOKS_CONFIG) as f:
        ids = [entry["id"] for entry in yaml.safe_load(f)["looks"]]

    assert list(registry.looks) == ids


def test_look_accepts_known_ids(registry):
    assert registry.is_valid("look", "off")
    assert registry.is_valid("look", "standard")
    assert registry.is_valid("look", "vista_100")


@pytest.mark.parametrize("value", ["", "OFF", "STANDARD", "unknown", None, False, True, 0, 1, 2.0, ["off"]])
def test_look_rejects_other_values(registry, value):
    assert not registry.is_valid("look", value)


def test_look_converts_text_unchanged(registry):
    assert registry.convert("look", "vista_100") == "vista_100"
    assert registry.convert("look", "off") == "off"


def test_look_convert_returns_str(registry):
    assert type(registry.convert("look", "standard")) is str


def test_tmp_registry_loads_looks_next_to_parameters(tmp_look_registry):
    assert list(tmp_look_registry.looks) == ["off", "standard", "zed", "alpha"]
    assert tmp_look_registry.looks["zed"] == {"label": "ZED", "style": "pack|Zed"}
    assert tmp_look_registry.looks["off"] == {"label": "OFF", "style": None}


def test_tmp_registry_validates_against_its_own_looks(tmp_look_registry):
    assert tmp_look_registry.is_valid("look", "zed")
    assert not tmp_look_registry.is_valid("look", "vista_100")


def test_registry_without_look_parameter_has_no_looks(tmp_path):
    path = write_config(tmp_path, {"iso": ISO_PARAMETER})

    assert ParameterRegistry(path).looks == {}


def test_registry_without_look_parameter_ignores_looks_file(tmp_path):
    path = write_config(tmp_path, {"iso": ISO_PARAMETER}, TMP_LOOKS)

    assert ParameterRegistry(path).looks == {}


def test_registry_without_look_parameter_ignores_broken_looks_file(tmp_path):
    path = write_config(tmp_path, {"iso": ISO_PARAMETER}, "looks: [: broken")

    assert ParameterRegistry(path).looks == {}


@pytest.fixture
def real_looks():
    with open(LOOKS_CONFIG) as f:
        return yaml.safe_load(f)["looks"]


def test_looks_file_has_55_entries(real_looks):
    assert len(real_looks) == 55


def test_look_ids_are_unique_strings(real_looks):
    ids = [entry["id"] for entry in real_looks]

    assert all(isinstance(i, str) for i in ids)
    assert len(set(ids)) == len(ids)


def test_look_labels_are_unique(real_looks):
    labels = [entry["label"] for entry in real_looks]

    assert len(set(labels)) == len(labels)


def test_look_labels_fit_the_display(real_looks):
    assert all(len(entry["label"]) <= 15 for entry in real_looks)


def test_off_and_standard_have_no_style(real_looks):
    assert [e["id"] for e in real_looks[:2]] == ["off", "standard"]
    assert all(not e.get("style") for e in real_looks[:2])


def test_film_looks_have_a_style(real_looks):
    assert all(e.get("style") for e in real_looks[2:])


def test_film_look_styles_are_unique(real_looks):
    styles = [e["style"] for e in real_looks[2:]]

    assert len(set(styles)) == len(styles)


def test_every_look_style_exists_in_style_pack(real_looks):
    names = set()
    for path in Path(STYLES).glob("*.dtstyle"):
        names.add(ET.parse(path).getroot().find("info/name").text)

    missing = [e["style"] for e in real_looks[2:] if e["style"] not in names]

    assert missing == []
