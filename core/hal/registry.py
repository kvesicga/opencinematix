import importlib
from typing import NamedTuple


class Entry(NamedTuple):
    module: str
    cls: str
    capabilities: frozenset


DRIVERS = {
    "rotary_encoder": Entry(
        "core.hal.drivers.rotary_encoder", "RotaryEncoder", frozenset({"RelativeDelta"})
    ),
    "push_button": Entry(
        "core.hal.drivers.push_button", "PushButton", frozenset({"DiscreteTrigger", "TwoState"})
    ),
    "oled_display": Entry(
        "core.hal.drivers.oled_display", "OledDisplay", frozenset({"TextSurface"})
    ),
    "framebuffer": Entry(
        "core.hal.drivers.framebuffer", "Framebuffer", frozenset({"ImageSurface"})
    ),
}


def _entry(driver):
    try:
        return DRIVERS[driver]
    except KeyError:
        raise ValueError(f"unknown driver: {driver}") from None


def capabilities(driver):
    return _entry(driver).capabilities


def driver_class(driver):
    entry = _entry(driver)
    return getattr(importlib.import_module(entry.module), entry.cls)


def build(device):
    return driver_class(device["driver"])(**device["config"])
