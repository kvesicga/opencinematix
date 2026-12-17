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
    assert len(registry.parameters) == 8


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


PRESETS_CONFIG = "config/presets.yaml"
STYLES = "post/styles/t3mujinpack"

SENSOR = {
    "sensor": "test",
    "packing": "P",
    "default_mode": "m",
    "modes": {"m": {"width": 1, "height": 1, "bit_depth": 12, "max_fps": 30}},
}


def write_config(folder, parameters, presets = None):
    (folder / "sensors").mkdir()
    (folder / "sensors" / "test.yaml").write_text(yaml.safe_dump(SENSOR))
    path = folder / "parameters.yaml"
    path.write_text(yaml.safe_dump({"sensor": "test", "parameters": parameters}, sort_keys = False))
    if presets is not None:
        (folder / "presets.yaml").write_text(presets)
    return path


PRESET_PARAMETER = {"key": "preset", "type": "preset", "default": "off", "live": True, "label": "PRESET"}
ISO_PARAMETER = {"key": "iso", "type": "int", "values": [100, 200], "label": "ISO"}

TMP_PRESETS = """
presets:
  - {id: "off", label: "OFF"}
  - {id: zed, label: "ZED", style: "pack|Zed"}
  - {id: alpha, label: "ALPHA", style: "pack|Alpha"}
"""


@pytest.fixture
def tmp_preset_registry(tmp_path):
    path = write_config(tmp_path, {"iso": ISO_PARAMETER, "preset": PRESET_PARAMETER}, TMP_PRESETS)
    return ParameterRegistry(path)


def test_preset_parameter_definition(registry):
    definition = registry.parameters["preset"]

    assert definition["key"] == "preset"
    assert definition["type"] == "preset"
    assert definition["default"] == "off"
    assert definition["live"] is True
    assert definition["label"] == "PRESET"
    assert definition.get("menu", True)


def test_preset_sits_after_white_balance(registry):
    names = list(registry.parameters)

    assert names.index("preset") == names.index("white_balance") + 1
    assert names.index("sensor_mode") == names.index("noise_filter") + 1


def test_preset_resolves_redis_key_and_back(registry):
    assert registry.redis_key("preset") == "preset"
    assert registry.parameter_name("preset") == "preset"


def test_preset_does_not_need_confirm(registry):
    assert registry.needs_confirm("preset") is False


def test_real_registry_loads_presets(registry):
    assert len(registry.presets) == 54
    assert list(registry.presets)[0] == "off"
    assert list(registry.presets)[1] == "vista_100"
    assert "standard" not in registry.presets


def test_presets_off_id_is_string(registry):
    assert "off" in registry.presets
    assert False not in registry.presets


def test_presets_entries_have_label_and_style(registry):
    assert registry.presets["off"] == {"label": "OFF", "style": None}
    assert registry.presets["vista_100"]["label"] == "VISTA 100"
    assert registry.presets["vista_100"]["style"] == "t3mujinpack - Color Negative|Agfa Vista 100"


def test_presets_keep_file_order(registry):
    with open(PRESETS_CONFIG) as f:
        ids = [entry["id"] for entry in yaml.safe_load(f)["presets"]]

    assert list(registry.presets) == ids


def test_preset_accepts_known_ids(registry):
    assert registry.is_valid("preset", "off")
    assert registry.is_valid("preset", "vista_100")


@pytest.mark.parametrize("value", ["", "OFF", "standard", "STANDARD", "unknown", None, False, True, 0, 1, 2.0, ["off"]])
def test_preset_rejects_other_values(registry, value):
    assert not registry.is_valid("preset", value)


def test_preset_converts_text_unchanged(registry):
    assert registry.convert("preset", "vista_100") == "vista_100"
    assert registry.convert("preset", "off") == "off"


def test_preset_convert_returns_str(registry):
    assert type(registry.convert("preset", "vista_100")) is str


def test_tmp_registry_loads_presets_next_to_parameters(tmp_preset_registry):
    assert list(tmp_preset_registry.presets) == ["off", "zed", "alpha"]
    assert tmp_preset_registry.presets["zed"] == {"label": "ZED", "style": "pack|Zed"}
    assert tmp_preset_registry.presets["off"] == {"label": "OFF", "style": None}


def test_tmp_registry_validates_against_its_own_presets(tmp_preset_registry):
    assert tmp_preset_registry.is_valid("preset", "zed")
    assert not tmp_preset_registry.is_valid("preset", "vista_100")


def test_registry_without_preset_parameter_has_no_presets(tmp_path):
    path = write_config(tmp_path, {"iso": ISO_PARAMETER})

    assert ParameterRegistry(path).presets == {}


def test_registry_without_preset_parameter_ignores_presets_file(tmp_path):
    path = write_config(tmp_path, {"iso": ISO_PARAMETER}, TMP_PRESETS)

    assert ParameterRegistry(path).presets == {}


def test_registry_without_preset_parameter_ignores_broken_presets_file(tmp_path):
    path = write_config(tmp_path, {"iso": ISO_PARAMETER}, "presets: [: broken")

    assert ParameterRegistry(path).presets == {}


@pytest.fixture
def real_presets():
    with open(PRESETS_CONFIG) as f:
        return yaml.safe_load(f)["presets"]


def test_presets_file_has_54_entries(real_presets):
    assert len(real_presets) == 54


def test_preset_ids_are_unique_strings(real_presets):
    ids = [entry["id"] for entry in real_presets]

    assert all(isinstance(i, str) for i in ids)
    assert len(set(ids)) == len(ids)


def test_preset_labels_are_unique(real_presets):
    labels = [entry["label"] for entry in real_presets]

    assert len(set(labels)) == len(labels)


def test_preset_labels_fit_the_display(real_presets):
    assert all(len(entry["label"]) <= 15 for entry in real_presets)


def test_off_is_first_and_has_no_style(real_presets):
    assert real_presets[0]["id"] == "off"
    assert not real_presets[0].get("style")


def test_second_entry_is_a_film_style(real_presets):
    assert real_presets[1]["id"] != "off"
    assert real_presets[1].get("style")


def test_standard_is_not_a_preset(real_presets):
    assert "standard" not in [e["id"] for e in real_presets]


def test_film_presets_have_a_style(real_presets):
    assert all(e.get("style") for e in real_presets[1:])


def test_film_preset_styles_are_unique(real_presets):
    styles = [e["style"] for e in real_presets[1:]]

    assert len(set(styles)) == len(styles)


def test_every_preset_style_exists_in_style_pack(real_presets):
    names = set()
    for path in Path(STYLES).glob("*.dtstyle"):
        names.add(ET.parse(path).getroot().find("info/name").text)

    missing = [e["style"] for e in real_presets[1:] if e["style"] not in names]

    assert missing == []


def test_noise_filter_parameter_definition(registry):
    definition = registry.parameters["noise_filter"]

    assert definition["key"] == "noise_filter"
    assert definition["type"] == "choice"
    assert definition["values"] == ["off", "on"]
    assert definition["default"] == "off"
    assert definition["live"] is True
    assert definition["label"] == "NOISE FILTER"
    assert definition.get("menu", True)


def test_noise_filter_sits_right_after_preset(registry):
    names = list(registry.parameters)

    assert names.index("noise_filter") == names.index("preset") + 1


def test_noise_filter_resolves_redis_key_and_back(registry):
    assert registry.redis_key("noise_filter") == "noise_filter"
    assert registry.parameter_name("noise_filter") == "noise_filter"


def test_noise_filter_does_not_need_confirm(registry):
    assert registry.needs_confirm("noise_filter") is False


@pytest.mark.parametrize("value", ["off", "on"])
def test_noise_filter_accepts_its_values(registry, value):
    assert registry.is_valid("noise_filter", value)


@pytest.mark.parametrize("value", ["OFF", "ON", "medium", "", None, 1, 0, False, True, ["off"]])
def test_noise_filter_rejects_other_values(registry, value):
    assert not registry.is_valid("noise_filter", value)


@pytest.mark.parametrize("value", ["off", "on"])
def test_noise_filter_converts_text_unchanged(registry, value):
    assert registry.convert("noise_filter", value) == value
    assert type(registry.convert("noise_filter", value)) is str


def test_choice_type_uses_its_own_values(tmp_path):
    tone = {"key": "tone", "type": "choice", "values": ["soft", "hard"], "default": "soft", "label": "TONE"}
    path = write_config(tmp_path, {"iso": ISO_PARAMETER, "tone": tone})
    custom = ParameterRegistry(path)

    assert custom.is_valid("tone", "hard")
    assert not custom.is_valid("tone", "fast")
    assert not custom.is_valid("tone", None)
    assert custom.convert("tone", "soft") == "soft"


@pytest.mark.parametrize("raw, key", [
    ("4056:3040:12:P", "4056x3040x12"),
    ("2028:1080:10:P", "2028x1080x10"),
    ("2028:1520:12:U", "2028x1520x12"),
    ("1332:990:12:P", "1332x990x12"),
])
def test_convert_sensor_mode_maps_redis_value_to_mode_key(registry, raw, key):
    assert registry.convert("sensor_mode", raw) == key


@pytest.mark.parametrize("key", ["4056x3040x12", "2028x1080x10"])
def test_convert_sensor_mode_keeps_mode_key(registry, key):
    assert registry.convert("sensor_mode", key) == key


@pytest.mark.parametrize("raw", [
    "999:999:12:P",
    "4056:3040:10:P",
    "garbage",
    "",
    "4056:3040:12",
    "a:b:c:P",
    "999x999x12",
])
def test_convert_sensor_mode_returns_none_for_unknown_or_malformed(registry, raw):
    assert registry.convert("sensor_mode", raw) is None
