import pytest
import yaml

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
    assert controller.view()[0][0] == "ISO"


def test_browse_selects_first_row_initially(controller):
    assert controller.view()[1] == 0


def test_browse_has_exactly_the_menu_parameters(controller):
    lines, _ = controller.view()

    assert lines == ["ISO", "SHUTTER", "FPS", "WB", "PRESET", "NOISE FILTER", "MODE"]


def test_browse_leaves_out_recording(controller):
    lines, _ = controller.view()

    assert "REC" not in lines


def test_registry_still_knows_recording(registry):
    assert "is_recording" in registry.parameters


def test_press_on_every_browse_entry_enters_edit(registry, camera):
    count = len(MenuController(registry, camera).view()[0])

    for position in range(count):
        controller = MenuController(registry, camera)
        controller.rotate(position)
        controller.press()

        assert controller.mode == "edit"


def test_rotate_in_browse_changes_selected_parameter(controller):
    controller.rotate(1)

    assert controller.view() == (["ISO", "SHUTTER", "FPS", "WB", "PRESET", "NOISE FILTER", "MODE"], 1)


def test_press_in_browse_enters_edit_mode(controller):
    controller.press()

    assert controller.mode == "edit"


def test_edit_lists_values_of_selected_parameter(controller):
    controller.press()

    assert controller.view() == (["100", "200", "400", "800", "1600", "3200"], 0)


def test_edit_lists_white_balance_labels(controller):
    controller.rotate(3)
    controller.press()

    assert controller.view() == (
        ["AUTO", "2800K", "3200K", "4300K", "5000K", "5600K", "6500K", "7500K"],
        0,
    )


def test_edit_white_balance_starts_on_auto_by_default(controller):
    controller.rotate(3)
    controller.press()
    lines, selected = controller.view()

    assert lines[selected] == "AUTO"


def test_edit_white_balance_starts_on_current_camera_value(registry):
    camera = FakeCamera(values = {"white_balance": 5600})
    controller = MenuController(registry, camera)

    controller.rotate(3)
    controller.press()
    lines, selected = controller.view()

    assert lines[selected] == "5600K"
    assert selected == 5


def test_edit_white_balance_starts_on_auto_when_camera_says_auto(registry):
    camera = FakeCamera(values = {"white_balance": "auto"})
    controller = MenuController(registry, camera)

    controller.rotate(3)
    controller.press()

    assert controller.view()[1] == 0


def test_edit_shows_sensor_mode_names(controller):
    controller.rotate(6)
    controller.press()
    lines, selected = controller.view()

    assert lines[selected] == "2028x1080x12"
    assert selected == 0


def test_rotate_in_edit_writes_immediately_for_plain_values(controller, camera):
    controller.press()
    controller.rotate(1)

    assert camera.calls == [("iso", 200)]


def test_rotate_in_edit_writes_kelvin_int_for_white_balance(controller, camera):
    controller.rotate(3)
    controller.press()
    controller.rotate(1)

    assert camera.calls == [("white_balance", 2800)]
    assert type(camera.calls[0][1]) is int


def test_rotate_in_edit_writes_auto_for_white_balance(registry):
    camera = FakeCamera(values = {"white_balance": 2800})
    controller = MenuController(registry, camera)
    controller.rotate(3)
    controller.press()
    controller.rotate(-1)

    assert camera.calls == [("white_balance", "auto")]


def test_rotate_in_edit_writes_matching_kelvin_from_current(registry):
    camera = FakeCamera(values = {"white_balance": 5600})
    controller = MenuController(registry, camera)
    controller.rotate(3)
    controller.press()
    controller.rotate(1)

    assert camera.calls == [("white_balance", 6500)]


def test_mode_does_not_write_while_turning(controller, camera):
    controller.rotate(6)
    controller.press()
    controller.rotate(1)

    assert camera.calls == []


def test_mode_writes_only_on_confirm(controller, camera):
    controller.rotate(6)
    controller.press()
    controller.rotate(4)
    controller.press()

    assert camera.calls == [("sensor_mode", "1332x990x12")]


def test_mode_confirm_returns_to_browse(controller):
    controller.rotate(6)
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
    lines, selected = controller.view()

    assert lines[selected] == "SHUTTER"


def test_view_without_capacity_returns_all_entries(controller):
    assert len(controller.view()[0]) == 7


def test_view_none_capacity_matches_default(controller):
    assert controller.view(None) == controller.view()


def test_browse_capacity_limits_line_count(controller):
    lines, _ = controller.view(3)

    assert len(lines) == 3


def test_browse_last_parameter_is_last_row_with_capacity(controller):
    controller.rotate(6)
    lines, selected = controller.view(3)

    assert lines[selected] == "MODE"
    assert selected == 2


def test_browse_wrap_backward_shows_last_parameter_with_capacity(controller):
    controller.rotate(-1)
    lines, selected = controller.view(3)

    assert lines[selected] == "MODE"


def test_edit_capacity_shows_selection_near_end_of_list(registry):
    camera = FakeCamera(values = {"fps": 60})
    controller = MenuController(registry, camera)

    controller.rotate(2)
    controller.press()
    lines, selected = controller.view(5)

    assert len(lines) == 5
    assert lines[selected] == "60"
    assert selected == 4


def test_edit_capacity_keeps_selection_visible_after_rotate(registry):
    camera = FakeCamera(values = {"fps": 60})
    controller = MenuController(registry, camera)

    controller.rotate(2)
    controller.press()
    controller.view(5)
    controller.rotate(-4)
    lines, selected = controller.view(5)

    assert lines[selected] == "29.97"


def test_edit_capacity_without_current_value_starts_at_top(controller):
    controller.rotate(2)
    controller.press()
    lines, selected = controller.view(5)

    assert lines[0] == "23.976"
    assert selected == 0


SENSOR = {
    "sensor": "test",
    "packing": "P",
    "default_mode": "m1",
    "modes": {"m1": {"width": 1, "height": 1, "bit_depth": 12, "max_fps": 30}},
}

HIDDEN_CONFIG = {
    "sensor": "test",
    "parameters": {
        "iso": {"key": "iso", "type": "int", "values": [100, 200], "label": "ISO"},
        "rec": {"key": "rec", "type": "bool", "label": "REC", "menu": False},
        "fps": {"key": "fps", "type": "int", "values": [24, 25], "label": "FPS", "menu": True},
    },
}


@pytest.fixture
def hidden_registry(tmp_path):
    (tmp_path / "sensors").mkdir()
    (tmp_path / "sensors" / "test.yaml").write_text(yaml.safe_dump(SENSOR))
    path = tmp_path / "parameters.yaml"
    path.write_text(yaml.safe_dump(HIDDEN_CONFIG, sort_keys = False))
    return ParameterRegistry(path)


def test_menu_false_parameter_is_left_out_of_browse(hidden_registry, camera):
    controller = MenuController(hidden_registry, camera)

    assert controller.view()[0] == ["ISO", "FPS"]


def test_parameter_without_menu_key_is_included(hidden_registry, camera):
    controller = MenuController(hidden_registry, camera)

    assert "ISO" in controller.view()[0]


def test_menu_false_parameter_stays_in_registry(hidden_registry):
    assert "rec" in hidden_registry.parameters


def test_press_after_hidden_parameter_edits_the_right_one(hidden_registry, camera):
    controller = MenuController(hidden_registry, camera)

    controller.rotate(1)
    controller.press()

    assert controller.view()[0] == ["24", "25"]


def preset_ids():
    with open("config/presets.yaml") as f:
        return [entry["id"] for entry in yaml.safe_load(f)["presets"]]


def preset_labels():
    with open("config/presets.yaml") as f:
        return [entry["label"] for entry in yaml.safe_load(f)["presets"]]


def open_preset(registry, camera):
    controller = MenuController(registry, camera)
    controller.rotate(4)
    controller.press()
    return controller


def test_browse_shows_preset_label_after_wb(controller):
    controller.rotate(4)
    lines, selected = controller.view()

    assert lines[selected] == "PRESET"
    assert lines[selected - 1] == "WB"


def test_edit_lists_preset_labels(registry, camera):
    controller = open_preset(registry, camera)

    assert controller.view()[0] == preset_labels()
    assert len(controller.view()[0]) == 54


def test_edit_preset_starts_on_current_camera_value(registry):
    camera = FakeCamera(values = {"preset": "vista_200"})
    controller = open_preset(registry, camera)
    lines, selected = controller.view()

    assert lines[selected] == "VISTA 200"
    assert selected == preset_ids().index("vista_200")


def test_edit_preset_starts_on_off_when_camera_says_off(registry):
    camera = FakeCamera(values = {"preset": "off"})
    controller = open_preset(registry, camera)

    assert controller.view()[1] == 0


def test_edit_preset_lists_no_standard(registry, camera):
    controller = open_preset(registry, camera)

    assert "STANDARD" not in controller.view()[0]


def test_edit_preset_starts_on_top_when_camera_has_no_value(registry, camera):
    controller = open_preset(registry, camera)

    assert controller.view()[1] == 0


def test_rotate_in_edit_writes_preset_id_immediately(registry):
    camera = FakeCamera(values = {"preset": "off"})
    controller = open_preset(registry, camera)
    controller.rotate(1)

    assert camera.calls == [("preset", "vista_100")]


def test_rotate_in_edit_writes_id_not_label(registry):
    camera = FakeCamera(values = {"preset": "vista_100"})
    controller = open_preset(registry, camera)
    controller.rotate(1)

    assert camera.calls == [("preset", "vista_200")]


def test_preset_press_writes_nothing_more(registry):
    camera = FakeCamera(values = {"preset": "off"})
    controller = open_preset(registry, camera)
    controller.rotate(1)
    controller.press()

    assert camera.calls == [("preset", "vista_100")]
    assert controller.mode == "browse"


PRESET_PARAMETERS = {
    "iso": {"key": "iso", "type": "int", "values": [100, 200], "label": "ISO"},
    "preset": {"key": "preset", "type": "preset", "default": "off", "live": True, "label": "PRESET"},
}

PRESETS = {
    "presets": [
        {"id": "off", "label": "OFF"},
        {"id": "warm", "label": "WARM", "style": "pack|Warm"},
    ],
}


@pytest.fixture
def preset_registry(tmp_path):
    (tmp_path / "sensors").mkdir()
    (tmp_path / "sensors" / "test.yaml").write_text(yaml.safe_dump(SENSOR))
    config = {"sensor": "test", "parameters": PRESET_PARAMETERS}
    path = tmp_path / "parameters.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys = False))
    (tmp_path / "presets.yaml").write_text(yaml.safe_dump(PRESETS, sort_keys = False))
    return ParameterRegistry(path)


def test_edit_preset_uses_presets_file_next_to_parameters(preset_registry):
    camera = FakeCamera(values = {"preset": "warm"})
    controller = MenuController(preset_registry, camera)
    controller.rotate(1)
    controller.press()

    assert controller.view() == (["OFF", "WARM"], 1)


def test_edit_preset_custom_writes_id(preset_registry):
    camera = FakeCamera(values = {"preset": "off"})
    controller = MenuController(preset_registry, camera)
    controller.rotate(1)
    controller.press()
    controller.rotate(1)

    assert camera.calls == [("preset", "warm")]


def open_noise_filter(registry, camera):
    controller = MenuController(registry, camera)
    controller.rotate(5)
    controller.press()
    return controller


def test_browse_shows_noise_filter_right_after_preset(controller):
    controller.rotate(5)
    lines, selected = controller.view()

    assert lines[selected] == "NOISE FILTER"
    assert lines[selected - 1] == "PRESET"


def test_edit_lists_noise_filter_values_in_upper_case(registry, camera):
    controller = open_noise_filter(registry, camera)

    assert controller.view() == (["OFF", "ON"], 0)


def test_edit_noise_filter_starts_on_current_camera_value(registry):
    camera = FakeCamera(values = {"noise_filter": "on"})
    controller = open_noise_filter(registry, camera)

    assert controller.view() == (["OFF", "ON"], 1)


def test_edit_noise_filter_starts_on_top_when_camera_has_no_value(registry, camera):
    controller = open_noise_filter(registry, camera)

    assert controller.view()[1] == 0


def test_rotate_in_edit_writes_noise_filter_value_immediately(registry):
    camera = FakeCamera(values = {"noise_filter": "off"})
    controller = open_noise_filter(registry, camera)
    controller.rotate(1)

    assert camera.calls == [("noise_filter", "on")]


def test_noise_filter_press_writes_nothing_more(registry):
    camera = FakeCamera(values = {"noise_filter": "off"})
    controller = open_noise_filter(registry, camera)
    controller.rotate(1)
    controller.press()

    assert camera.calls == [("noise_filter", "on")]
    assert controller.mode == "browse"


def test_edit_choice_uses_its_own_values(tmp_path):
    parameters = {
        "iso": {"key": "iso", "type": "int", "values": [100, 200], "label": "ISO"},
        "tone": {"key": "tone", "type": "choice", "values": ["soft", "hard"], "default": "soft", "live": True, "label": "TONE"},
    }
    (tmp_path / "sensors").mkdir()
    (tmp_path / "sensors" / "test.yaml").write_text(yaml.safe_dump(SENSOR))
    path = tmp_path / "parameters.yaml"
    path.write_text(yaml.safe_dump({"sensor": "test", "parameters": parameters}, sort_keys = False))
    controller = MenuController(ParameterRegistry(path), FakeCamera(values = {"tone": "hard"}))
    controller.rotate(1)
    controller.press()

    assert controller.view() == (["SOFT", "HARD"], 1)


class ConvertingCamera(FakeCamera):
    """Returns camera values through the registry conversion like CameraState."""

    def __init__(self, registry, raw):
        super().__init__()
        self.registry = registry
        self.raw = raw

    def get(self, parameter):
        return self.registry.convert(parameter, self.raw)


def test_edit_sensor_mode_starts_on_current_camera_mode(registry):
    camera = ConvertingCamera(registry, "4056:3040:12:P")
    controller = MenuController(registry, camera)

    controller.rotate(6)
    controller.press()
    lines, selected = controller.view()

    assert lines[selected] == "4056x3040x12"
    assert selected == lines.index("4056x3040x12")
