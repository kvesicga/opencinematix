import pytest

from ui.menu_controller import MenuController

PARAMETERS = {
    "ISO": [100, 200, 400, 800],
    "WB": ["auto", "daylight", "cloudy"],
}


@pytest.fixture
def controller():
    return MenuController(PARAMETERS)


def test_starts_in_browse_mode(controller):
    assert controller.mode == "browse"


def test_browse_lists_parameter_names(controller):
    assert controller.lines() == ["> ISO", "  WB"]


def test_rotate_in_browse_changes_selected_parameter(controller):
    controller.rotate(1)

    assert controller.lines() == ["  ISO", "> WB"]


def test_press_in_browse_enters_edit_mode(controller):
    controller.press()

    assert controller.mode == "edit"


def test_edit_lists_values_of_selected_parameter(controller):
    controller.press()

    assert controller.lines() == ["> 100", "  200", "  400", "  800"]


def test_rotate_in_edit_changes_selected_value(controller):
    controller.press()
    controller.rotate(2)

    assert controller.lines() == ["  100", "  200", "> 400", "  800"]


def test_press_in_edit_returns_to_browse(controller):
    controller.press()
    controller.press()

    assert controller.mode == "browse"


def test_press_in_edit_returns_to_correct_browse_position(controller):
    controller.rotate(1)
    controller.press()
    controller.press()

    assert controller.lines() == ["  ISO", "> WB"]
