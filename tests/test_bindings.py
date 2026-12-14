import sys
import textwrap

import pytest

from core.hal.bindings import load_controls

TARGETS = {
    "menu.rotate": ("RelativeDelta", True),
    "menu.press": ("DiscreteTrigger", True),
    "menu.display": ("TextSurface", True),
    "recording.trigger": ("TwoState", False),
}

DEVICES = """\
devices:
  - id: menu_encoder
    driver: rotary_encoder
    config: {pin_a: 17, pin_b: 27, rest: [0, 1]}
  - id: menu_button
    driver: push_button
    config: {pin: 22, debounce_ms: 50}
  - id: rec_button
    driver: push_button
    config: {pin: 5}
  - id: oled
    driver: oled_display
    config: {port: 1, address: 0x3c, rotate: 1}
"""

REQUIRED = """\
  - {from: menu_encoder, to: menu.rotate}
  - {from: menu_button, to: menu.press}
  - {from: oled, to: menu.display}
"""


@pytest.fixture
def load(tmp_path):
    def run(text, targets = TARGETS):
        path = tmp_path / "controls.yaml"
        path.write_text(textwrap.dedent(text))
        return load_controls(path, targets)

    return run


def full(extra = "", devices = DEVICES, bindings = REQUIRED):
    return devices + "bindings:\n" + bindings + extra


def test_loads_devices(load):
    controls = load(full())

    assert set(controls.devices) == {"menu_encoder", "menu_button", "rec_button", "oled"}
    assert controls.devices["menu_button"] == {
        "driver": "push_button",
        "config": {"pin": 22, "debounce_ms": 50},
    }


def test_loads_bindings(load):
    controls = load(full())

    assert controls.bindings == {
        "menu.rotate": {"device": "menu_encoder", "options": {}},
        "menu.press": {"device": "menu_button", "options": {}},
        "menu.display": {"device": "oled", "options": {}},
    }


def test_accepts_str_path(tmp_path):
    path = tmp_path / "controls.yaml"
    path.write_text(full())

    controls = load_controls(str(path), TARGETS)

    assert "menu.rotate" in controls.bindings


def test_options_are_every_key_except_from_and_to(load):
    controls = load(full("  - {from: rec_button, to: recording.trigger, hold_ms: 500}\n"))

    assert controls.bindings["recording.trigger"] == {
        "device": "rec_button",
        "options": {"hold_ms": 500},
    }


def test_list_values_in_config_become_tuples(load):
    controls = load(full())

    assert controls.devices["menu_encoder"]["config"]["rest"] == (0, 1)


def test_nested_lists_in_config_become_tuples(load):
    devices = """\
    devices:
      - id: menu_encoder
        driver: rotary_encoder
        config: {pin_a: 17, pin_b: 27, rest: [[0, 1], [1, 0]]}
      - id: menu_button
        driver: push_button
        config: {pin: 22}
      - id: oled
        driver: oled_display
    """
    controls = load(textwrap.dedent(devices) + "bindings:\n" + REQUIRED)

    assert controls.devices["menu_encoder"]["config"]["rest"] == ((0, 1), (1, 0))


def test_hex_address_stays_an_int(load):
    controls = load(full())

    assert controls.devices["oled"]["config"]["address"] == 60


def test_config_is_optional_and_defaults_to_empty(load):
    devices = """\
    devices:
      - id: menu_encoder
        driver: rotary_encoder
      - id: menu_button
        driver: push_button
      - id: oled
        driver: oled_display
    """
    controls = load(textwrap.dedent(devices) + "bindings:\n" + REQUIRED)

    assert controls.devices["oled"]["config"] == {}


def test_optional_target_may_stay_unbound(load):
    controls = load(full())

    assert "recording.trigger" not in controls.bindings


def test_unbound_device_is_kept(load):
    controls = load(full())

    assert "rec_button" in controls.devices


def test_validation_does_not_import_driver_modules(load, monkeypatch):
    for name in (
        "core.hal.drivers.rotary_encoder",
        "core.hal.drivers.push_button",
        "core.hal.drivers.oled_display",
    ):
        monkeypatch.delitem(sys.modules, name, raising = False)

    load(full())

    assert "core.hal.drivers.push_button" not in sys.modules
    assert "core.hal.drivers.rotary_encoder" not in sys.modules
    assert "core.hal.drivers.oled_display" not in sys.modules


def test_empty_file_is_rejected(load):
    with pytest.raises(ValueError):
        load("")


def test_non_mapping_file_is_rejected(load):
    with pytest.raises(ValueError):
        load("- a\n- b\n")


def test_missing_devices_is_rejected(load):
    with pytest.raises(ValueError, match = "devices"):
        load("bindings:\n" + REQUIRED)


def test_missing_bindings_is_rejected(load):
    with pytest.raises(ValueError, match = "bindings"):
        load(DEVICES)


def test_devices_not_a_list_is_rejected(load):
    with pytest.raises(ValueError, match = "devices"):
        load("devices: {id: a}\nbindings: []\n")


def test_bindings_not_a_list_is_rejected(load):
    with pytest.raises(ValueError, match = "bindings"):
        load(DEVICES + "bindings: {from: a}\n")


def test_device_without_id_is_rejected(load):
    text = "devices:\n  - driver: push_button\nbindings: []\n"

    with pytest.raises(ValueError, match = "id"):
        load(text, targets = {})


def test_device_with_non_string_id_is_rejected(load):
    text = "devices:\n  - {id: 5, driver: push_button}\nbindings: []\n"

    with pytest.raises(ValueError, match = "id"):
        load(text, targets = {})


def test_device_without_driver_is_rejected(load):
    text = "devices:\n  - id: lonely\nbindings: []\n"

    with pytest.raises(ValueError, match = "lonely"):
        load(text, targets = {})


def test_duplicate_device_id_is_rejected(load):
    devices = DEVICES + "  - {id: oled, driver: oled_display}\n"

    with pytest.raises(ValueError, match = "oled"):
        load(full(devices = devices))


def test_unknown_driver_is_rejected(load):
    devices = DEVICES + "  - {id: gizmo, driver: flux_capacitor}\n"

    with pytest.raises(ValueError, match = "flux_capacitor"):
        load(full(devices = devices))


def test_config_not_a_mapping_is_rejected(load):
    devices = DEVICES + "  - {id: gizmo, driver: push_button, config: [1, 2]}\n"

    with pytest.raises(ValueError, match = "gizmo"):
        load(full(devices = devices))


def test_binding_without_from_is_rejected(load):
    with pytest.raises(ValueError, match = "from"):
        load(full("  - {to: recording.trigger}\n"))


def test_binding_without_to_is_rejected(load):
    with pytest.raises(ValueError, match = "to"):
        load(full("  - {from: rec_button}\n"))


@pytest.mark.parametrize("value", ["[menu_button]", "5", "null", "true", "{a: b}"])
def test_binding_from_not_a_string_is_rejected(load, value):
    with pytest.raises(ValueError, match = "from"):
        load(full(f"  - {{from: {value}, to: recording.trigger}}\n"))


@pytest.mark.parametrize("value", ["[recording.trigger]", "5", "null", "true", "{a: b}"])
def test_binding_to_not_a_string_is_rejected(load, value):
    with pytest.raises(ValueError, match = "to"):
        load(full(f"  - {{from: rec_button, to: {value}}}\n"))


def test_binding_from_unknown_device_is_rejected(load):
    with pytest.raises(ValueError, match = "ghost"):
        load(full("  - {from: ghost, to: recording.trigger}\n"))


def test_binding_to_unknown_target_is_rejected(load):
    with pytest.raises(ValueError, match = "no.such.target"):
        load(full("  - {from: rec_button, to: no.such.target}\n"))


def test_driver_without_needed_capability_is_rejected(load):
    bindings = """\
      - {from: menu_button, to: menu.rotate}
      - {from: menu_button, to: menu.press}
      - {from: oled, to: menu.display}
    """

    with pytest.raises(ValueError, match = "menu.rotate"):
        load(full(bindings = textwrap.dedent(bindings)))


def test_two_state_target_rejects_a_display(load):
    with pytest.raises(ValueError, match = "recording.trigger"):
        load(full("  - {from: oled, to: recording.trigger}\n"))


def test_same_target_bound_twice_is_rejected(load):
    with pytest.raises(ValueError, match = "menu.press"):
        load(full("  - {from: rec_button, to: menu.press}\n"))


def test_required_target_unbound_is_rejected(load):
    bindings = """\
      - {from: menu_encoder, to: menu.rotate}
      - {from: oled, to: menu.display}
    """

    with pytest.raises(ValueError, match = "menu.press"):
        load(full(bindings = textwrap.dedent(bindings)))


def test_one_device_may_feed_two_targets(load):
    extra = "  - {from: menu_button, to: recording.trigger}\n"

    controls = load(full(extra))

    assert controls.bindings["recording.trigger"]["device"] == "menu_button"
