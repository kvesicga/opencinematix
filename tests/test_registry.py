import inspect
import sys
import types

import pytest

from core.hal import capabilities as caps
from core.hal import registry

EXPECTED = {
    "rotary_encoder": ("core.hal.drivers.rotary_encoder", "RotaryEncoder", {"RelativeDelta"}),
    "push_button": ("core.hal.drivers.push_button", "PushButton", {"DiscreteTrigger", "TwoState"}),
    "oled_display": ("core.hal.drivers.oled_display", "OledDisplay", {"TextSurface"}),
    "framebuffer": ("core.hal.drivers.framebuffer", "Framebuffer", {"ImageSurface"}),
}


def capability_names():
    return {
        name
        for name, obj in inspect.getmembers(caps, inspect.isclass)
        if obj.__module__ == caps.__name__
    }


class Widget:
    def __init__(self, pin, mode = "x"):
        self.pin = pin
        self.mode = mode


@pytest.fixture
def fake_driver(monkeypatch):
    module = types.ModuleType("fake_hal_module")
    module.Widget = Widget
    monkeypatch.setitem(sys.modules, "fake_hal_module", module)
    entry = types.SimpleNamespace(
        module = "fake_hal_module",
        cls = "Widget",
        capabilities = frozenset({"TwoState"}),
    )
    monkeypatch.setitem(registry.DRIVERS, "widget", entry)
    return entry


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_table_entry_names_module_and_class(name):
    module, cls, _ = EXPECTED[name]

    entry = registry.DRIVERS[name]

    assert entry.module == module
    assert entry.cls == cls


def test_table_has_exactly_the_known_drivers():
    assert set(registry.DRIVERS) == set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_capabilities_match_the_table(name):
    assert registry.capabilities(name) == frozenset(EXPECTED[name][2])


def test_capabilities_returns_a_frozenset():
    assert isinstance(registry.capabilities("push_button"), frozenset)


def test_capabilities_unknown_driver_names_it():
    with pytest.raises(ValueError, match = "nope"):
        registry.capabilities("nope")


def test_driver_class_unknown_driver_names_it():
    with pytest.raises(ValueError, match = "nope"):
        registry.driver_class("nope")


def test_capabilities_does_not_import_the_driver(monkeypatch):
    monkeypatch.delitem(sys.modules, "core.hal.drivers.push_button", raising = False)

    registry.capabilities("push_button")

    assert "core.hal.drivers.push_button" not in sys.modules


def test_driver_class_imports_lazily_and_returns_the_class(fake_driver):
    assert registry.driver_class("widget") is Widget


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_declared_capabilities_equal_the_class_hierarchy(name):
    cls = registry.driver_class(name)

    actual = {
        cap for cap in capability_names() if issubclass(cls, getattr(caps, cap))
    }

    assert registry.DRIVERS[name].capabilities == actual


def test_build_passes_config_as_keyword_arguments(fake_driver):
    device = {"id": "w1", "driver": "widget", "config": {"pin": 7, "mode": "y"}}

    built = registry.build(device)

    assert isinstance(built, Widget)
    assert built.pin == 7
    assert built.mode == "y"


def test_build_with_unknown_driver_raises_value_error():
    with pytest.raises(ValueError, match = "nope"):
        registry.build({"id": "w1", "driver": "nope", "config": {}})
