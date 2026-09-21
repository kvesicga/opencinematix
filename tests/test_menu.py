import pytest

from ui.menu import Menu

ENTRIES = ["ISO", "SHUTTER", "FPS", "WB"]


@pytest.fixture
def menu():
    return Menu(ENTRIES)


def test_starts_on_first_entry(menu):
    assert menu.selected == "ISO"


def test_one_step_moves_down(menu):
    menu.rotate(1)

    assert menu.selected == "SHUTTER"


def test_one_step_moves_up(menu):
    menu.rotate(1)
    menu.rotate(-1)

    assert menu.selected == "ISO"


def test_wraps_past_the_end(menu):
    menu.rotate(len(ENTRIES))

    assert menu.selected == "ISO"


def test_wraps_before_the_start(menu):
    menu.rotate(-1)

    assert menu.selected == "WB"


def test_lines_show_all_entries(menu):
    assert menu.lines() == ["> ISO", "  SHUTTER", "  FPS", "  WB"]


def test_marker_follows_selection(menu):
    menu.rotate(2)

    assert menu.lines() == ["  ISO", "  SHUTTER", "> FPS", "  WB"]
