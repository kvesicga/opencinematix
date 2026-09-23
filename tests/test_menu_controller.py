import pytest

from core.parameters import ParameterRegistry
from ui.menu_controller import MenuController

CONFIG = "config/parameters.yaml"


class FakeCamera:
    """Records every set() call instead of talking to Redis."""

    def __init__(self, values = None):
        self.calls = []
        self.values = values or {}

    def get(self, parameter):
        return self.values.get(parameter)

    def set(self, parameter, value):
        self.calls.append((parameter, value))


@pytest.fixture
def registry():
    return ParameterRegistry(CONFIG)


@pytest.fixture
def camera():
    return FakeCamera()


@pytest.fixture
def controller(registry, camera):
    return MenuController(registry, camera)


def test_starts_in_browse_mode(controller):
    assert controller.mode == "browse"


def test_browse_lists_parameter_labels(controller):
    assert controller.lines()[0] == "> ISO"


def test_rotate_in_browse_changes_selected_parameter(controller):
    controller.rotate(1)

    assert controller.lines()[1] == "> SHUTTER"


def test_press_in_browse_enters_edit_mode(controller):
    controller.press()

    assert controller.mode == "edit"


def test_edit_lists_values_of_selected_parameter(controller):
    controller.press()

    assert controller.lines() == ["> 100", "  200", "  400", "  800", "  1600", "  3200"]


def test_edit_shows_enum_names_not_numbers(controller):
    controller.rotate(3)
    controller.press()

    assert "> auto" in controller.lines()


def test_edit_starts_on_current_camera_value(registry):
    camera = FakeCamera(values = {"white_balance": 1})
    controller = MenuController(registry, camera)

    controller.rotate(3)
    controller.press()

    assert "> incandescent" in controller.lines()


def test_edit_shows_sensor_mode_names(controller):
    controller.rotate(4)
    controller.press()

    assert controller.lines()[0] == "> 2028x1080x12"


def test_rotate_in_edit_writes_immediately_for_plain_values(controller, camera):
    controller.press()
    controller.rotate(1)

    assert camera.calls == [("iso", 200)]


def test_rotate_in_edit_writes_enum_number_not_name(controller, camera):
    controller.rotate(3)
    controller.press()
    controller.rotate(1)

    assert camera.calls == [("white_balance", 1)]


def test_mode_does_not_write_while_turning(controller, camera):
    controller.rotate(4)
    controller.press()
    controller.rotate(1)

    assert camera.calls == []


def test_mode_writes_only_on_confirm(controller, camera):
    controller.rotate(4)
    controller.press()
    controller.rotate(4)
    controller.press()

    assert camera.calls == [("sensor_mode", "1332x990x12")]


def test_mode_confirm_returns_to_browse(controller):
    controller.rotate(4)
    controller.press()
    controller.press()

    assert controller.mode == "browse"


def test_press_in_edit_returns_to_browse_for_plain_values(controller):
    controller.press()
    controller.rotate(1)
    controller.press()

    assert controller.mode == "browse"


def test_press_in_edit_returns_to_correct_browse_position(controller):
    controller.rotate(1)
    controller.press()
    controller.press()

    assert controller.lines()[1] == "> SHUTTER"
