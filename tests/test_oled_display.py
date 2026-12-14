import importlib
import sys
import types
from contextlib import contextmanager

import pytest
from PIL import Image

NATIVE_WIDTH = 128
NATIVE_HEIGHT = 64


class FakeSh1106:
    def __init__(self, serial, **kwargs):
        self.serial = serial
        self.kwargs = kwargs
        self.width = NATIVE_WIDTH
        self.height = NATIVE_HEIGHT
        self.mode = "1"
        self.size = (NATIVE_WIDTH, NATIVE_HEIGHT)
        self.displayed = []
        self.clears = 0
        self.cleanups = 0

    def display(self, image):
        self.displayed.append(image)

    def clear(self):
        self.clears += 1

    def cleanup(self):
        self.cleanups += 1


@pytest.fixture
def driver(monkeypatch):
    i2c_calls = []

    def i2c(**kwargs):
        i2c_calls.append(kwargs)
        return ("serial", kwargs)

    @contextmanager
    def canvas(device):
        raise AssertionError("canvas must not be used")
        yield

    text_calls = []
    tiny_font = object()

    def text(draw, xy, txt, fill = None, font = None):
        text_calls.append({"xy": xy, "txt": txt, "fill": fill, "font": font})
        if txt:
            x, y = xy
            draw.rectangle([x, y, x + len(txt) * 4 - 1, y + 4], fill = fill)

    modules = {
        "luma": types.ModuleType("luma"),
        "luma.core": types.ModuleType("luma.core"),
        "luma.core.interface": types.ModuleType("luma.core.interface"),
        "luma.core.interface.serial": types.ModuleType("luma.core.interface.serial"),
        "luma.core.legacy": types.ModuleType("luma.core.legacy"),
        "luma.core.legacy.font": types.ModuleType("luma.core.legacy.font"),
        "luma.core.render": types.ModuleType("luma.core.render"),
        "luma.oled": types.ModuleType("luma.oled"),
        "luma.oled.device": types.ModuleType("luma.oled.device"),
    }
    modules["luma.core.interface.serial"].i2c = i2c
    modules["luma.core.render"].canvas = canvas
    modules["luma.oled.device"].sh1106 = FakeSh1106
    modules["luma.core.legacy"].text = text
    modules["luma.core.legacy"].font = modules["luma.core.legacy.font"]
    modules["luma.core.legacy.font"].TINY_FONT = tiny_font
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)

    name = "core.hal.drivers.oled_display"
    sys.modules.pop(name, None)
    module = importlib.import_module(name)
    module.i2c_calls = i2c_calls
    module.text_calls = text_calls
    module.tiny_font = tiny_font
    yield module
    sys.modules.pop(name, None)


@pytest.mark.parametrize("rotate", [0, 1, 2, 3])
def test_device_is_created_without_rotation(driver, rotate):
    display = driver.OledDisplay(rotate = rotate)
    assert display.device.kwargs.get("rotate", 0) == 0


def test_default_rotate_creates_native_device(driver):
    display = driver.OledDisplay()
    assert display.device.kwargs.get("rotate", 0) == 0


def test_address_and_port_reach_bus(driver):
    driver.OledDisplay(address = 0x3d, port = 3)
    assert driver.i2c_calls == [{"port": 3, "address": 0x3d}]


def test_line_height_is_nine(driver):
    assert driver.LINE_HEIGHT == 9


@pytest.mark.parametrize("rotate, capacity", [(0, 7), (1, 14), (2, 7), (3, 14)])
def test_capacity_follows_rotated_height(driver, rotate, capacity):
    display = driver.OledDisplay(rotate = rotate)
    assert display.capacity == capacity


def portrait(image, rotate):
    return image.rotate(90 * rotate, expand = True)


def lit(frame, box):
    left, top, right, bottom = box
    return [
        (x, y)
        for y in range(top, bottom + 1)
        for x in range(left, right + 1)
        if frame.getpixel((x, y))
    ]


def band_box(frame, row):
    return (0, row * 9, frame.size[0] - 1, row * 9 + 8)


@pytest.mark.parametrize("rotate", [0, 1, 2, 3])
def test_show_displays_one_native_image(driver, rotate):
    display = driver.OledDisplay(rotate = rotate)
    display.show(["#####"])
    assert len(display.device.displayed) == 1
    image = display.device.displayed[0]
    assert image.size == (NATIVE_WIDTH, NATIVE_HEIGHT)
    assert image.mode == "1"


@pytest.mark.parametrize("rotate", [0, 1, 2, 3])
def test_show_with_selected_displays_one_native_image(driver, rotate):
    display = driver.OledDisplay(rotate = rotate)
    display.show(["a", "b"], 1)
    assert len(display.device.displayed) == 1
    image = display.device.displayed[0]
    assert image.size == (NATIVE_WIDTH, NATIVE_HEIGHT)
    assert image.mode == "1"


def test_each_show_displays_once(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["a"])
    display.show(["b"])
    assert len(display.device.displayed) == 2


def test_selected_defaults_to_none(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["abc"])
    assert [c["fill"] for c in driver.text_calls] == [1]
    assert display.device.displayed[0].getbbox() is not None


@pytest.mark.parametrize("rotate", [0, 1, 2, 3])
def test_text_is_drawn_at_row_offsets(driver, rotate):
    display = driver.OledDisplay(rotate = rotate)
    display.show(["a", "b", "c"])
    assert [c["xy"] for c in driver.text_calls] == [(1, 2), (1, 11), (1, 20)]
    assert [c["txt"] for c in driver.text_calls] == ["a", "b", "c"]


def test_text_uses_tiny_font(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["a", "b"], 0)
    assert [c["font"] for c in driver.text_calls] == [driver.tiny_font] * 2


def test_non_string_lines_are_drawn_as_text(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show([42])
    assert driver.text_calls[0]["txt"] == "42"


@pytest.mark.parametrize("rotate", [0, 1, 2, 3])
def test_first_line_is_lit_in_top_rows_of_rotated_frame(driver, rotate):
    display = driver.OledDisplay(rotate = rotate)
    display.show(["#####"])
    frame = portrait(display.device.displayed[0], rotate)
    expected = (64, 128) if rotate in (1, 3) else (128, 64)
    assert frame.size == expected
    assert frame.getbbox() == (1, 2, 21, 7)


def test_rotate_one_native_image_is_not_top_aligned(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["#####"])
    native = display.device.displayed[0]
    assert native.getbbox() is not None
    assert native.getbbox()[2] >= NATIVE_WIDTH - 9


def test_second_line_is_below_first(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["", "#####"])
    frame = portrait(display.device.displayed[0], 1)
    assert frame.getbbox() == (1, 11, 21, 16)


def test_empty_lines_draw_blank_image(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show([])
    assert len(display.device.displayed) == 1
    assert display.device.displayed[0].getbbox() is None
    assert driver.text_calls == []


def test_previous_frame_does_not_leak_into_next(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["#####", "#####"], 1)
    display.show([])
    assert display.device.displayed[1].getbbox() is None


@pytest.mark.parametrize("rotate, capacity", [(0, 7), (1, 14), (2, 7), (3, 14)])
def test_lines_beyond_capacity_are_not_drawn(driver, rotate, capacity):
    display = driver.OledDisplay(rotate = rotate)
    display.show(["#####"] * 20)
    frame = portrait(display.device.displayed[0], rotate)
    assert len(driver.text_calls) == capacity
    assert frame.getbbox()[3] <= capacity * 9


@pytest.mark.parametrize("rotate", [0, 1, 2, 3])
def test_selected_row_is_a_full_width_band_with_inverted_text(driver, rotate):
    display = driver.OledDisplay(rotate = rotate)
    display.show(["abc", "def", "ghi"], 1)
    frame = portrait(display.device.displayed[0], rotate)
    width = frame.size[0]
    text_box = (1, 11, 12, 15)
    expected = {
        (x, y)
        for y in range(9, 18)
        for x in range(width)
        if not (text_box[0] <= x <= text_box[2] and text_box[1] <= y <= text_box[3])
    }
    assert set(lit(frame, band_box(frame, 1))) == expected


@pytest.mark.parametrize("rotate", [0, 1, 2, 3])
def test_band_does_not_spill_into_neighbour_rows(driver, rotate):
    display = driver.OledDisplay(rotate = rotate)
    display.show(["abc", "def", "ghi"], 1)
    frame = portrait(display.device.displayed[0], rotate)
    width, height = frame.size
    assert frame.crop((0, 0, width, 9)).getbbox() == (1, 2, 13, 7)
    assert frame.crop((0, 18, width, 27)).getbbox() == (1, 2, 13, 7)
    assert frame.crop((0, 27, width, height)).getbbox() is None


def test_fill_is_inverted_only_on_selected_row(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["a", "b", "c"], 1)
    assert [c["fill"] for c in driver.text_calls] == [1, 0, 1]


def test_selected_first_row(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["a", "b"], 0)
    frame = portrait(display.device.displayed[0], 1)
    assert [c["fill"] for c in driver.text_calls] == [0, 1]
    assert len(lit(frame, band_box(frame, 0))) == 64 * 9 - 4 * 5
    assert frame.getpixel((63, 0)) and frame.getpixel((0, 8))


def test_selected_last_visible_row(driver):
    display = driver.OledDisplay(rotate = 0)
    display.show(["a"] * 10, 6)
    frame = portrait(display.device.displayed[0], 0)
    assert frame.getpixel((127, 6 * 9 + 8))
    assert [c["fill"] for c in driver.text_calls] == [1] * 6 + [0]


def test_selected_none_draws_no_band(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["abc", "def"], None)
    frame = portrait(display.device.displayed[0], 1)
    assert [c["fill"] for c in driver.text_calls] == [1, 1]
    assert frame.getpixel((63, 0)) == 0
    assert frame.getpixel((0, 9)) == 0
    assert frame.crop((14, 0, 64, 128)).getbbox() is None


@pytest.mark.parametrize("selected", [3, 5, 99])
def test_selected_beyond_lines_draws_no_band(driver, selected):
    display = driver.OledDisplay(rotate = 1)
    display.show(["abc", "def", "ghi"], selected)
    frame = portrait(display.device.displayed[0], 1)
    assert [c["fill"] for c in driver.text_calls] == [1, 1, 1]
    assert frame.crop((14, 0, 64, 128)).getbbox() is None


def test_selected_beyond_capacity_draws_no_band(driver):
    display = driver.OledDisplay(rotate = 0)
    display.show(["abc"] * 20, 7)
    frame = portrait(display.device.displayed[0], 0)
    assert len(driver.text_calls) == 7
    assert [c["fill"] for c in driver.text_calls] == [1] * 7
    assert frame.crop((13, 0, 128, 64)).getbbox() is None


def test_selected_is_not_sticky_between_shows(driver):
    display = driver.OledDisplay(rotate = 1)
    display.show(["abc", "def"], 0)
    display.show(["abc", "def"])
    frame = portrait(display.device.displayed[1], 1)
    assert frame.crop((14, 0, 64, 128)).getbbox() is None


def test_clear_passes_through(driver):
    display = driver.OledDisplay()
    display.clear()
    assert display.device.clears == 1


def test_close_passes_through(driver):
    display = driver.OledDisplay()
    display.close()
    assert display.device.cleanups == 1
