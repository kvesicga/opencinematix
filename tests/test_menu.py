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


def test_view_shows_all_entries(menu):
    assert menu.view() == (["ISO", "SHUTTER", "FPS", "WB"], 0)


def test_selected_row_follows_selection(menu):
    menu.rotate(2)

    assert menu.view() == (["ISO", "SHUTTER", "FPS", "WB"], 2)


def test_view_lines_carry_no_marker_prefix(menu):
    lines, _ = menu.view()

    assert not any(line.startswith(("> ", "  ")) for line in lines)


MANY = ["A", "B", "C", "D", "E", "F", "G", "H"]


@pytest.fixture
def long_menu():
    return Menu(MANY)


def test_view_without_capacity_returns_everything(long_menu):
    lines, selected = long_menu.view()

    assert lines == MANY
    assert selected == 0


def test_view_none_capacity_returns_everything(long_menu):
    assert long_menu.view(None) == long_menu.view()


def test_capacity_limits_line_count(long_menu):
    lines, _ = long_menu.view(5)

    assert len(lines) == 5


def test_window_starts_at_top(long_menu):
    assert long_menu.view(5) == (["A", "B", "C", "D", "E"], 0)


def test_window_stays_while_selection_inside(long_menu):
    long_menu.view(5)
    long_menu.rotate(4)

    assert long_menu.view(5) == (["A", "B", "C", "D", "E"], 4)


def test_window_shifts_when_moving_past_bottom(long_menu):
    for _ in range(5):
        long_menu.rotate(1)
        view = long_menu.view(5)

    assert view == (["B", "C", "D", "E", "F"], 4)


def test_window_does_not_move_when_moving_back_inside(long_menu):
    for _ in range(5):
        long_menu.rotate(1)
        long_menu.view(5)
    long_menu.rotate(-2)

    assert long_menu.view(5) == (["B", "C", "D", "E", "F"], 2)


def test_window_shifts_when_moving_past_top(long_menu):
    for _ in range(7):
        long_menu.rotate(1)
        long_menu.view(5)
    for _ in range(5):
        long_menu.rotate(-1)
        view = long_menu.view(5)

    assert view == (["C", "D", "E", "F", "G"], 0)


def test_wrap_forward_shows_window_at_top(long_menu):
    for _ in range(len(MANY) - 1):
        long_menu.rotate(1)
        long_menu.view(5)
    long_menu.rotate(1)

    assert long_menu.view(5) == (["A", "B", "C", "D", "E"], 0)


def test_wrap_backward_shows_window_at_bottom(long_menu):
    long_menu.view(5)
    long_menu.rotate(-1)

    assert long_menu.view(5) == (["D", "E", "F", "G", "H"], 4)


def test_fewer_entries_than_capacity_show_all(menu):
    assert menu.view(10) == (["ISO", "SHUTTER", "FPS", "WB"], 0)


def test_entries_equal_to_capacity_show_all(menu):
    menu.rotate(3)

    assert menu.view(4) == (["ISO", "SHUTTER", "FPS", "WB"], 3)


def test_multi_step_down_keeps_selection_visible(long_menu):
    long_menu.rotate(6)
    lines, selected = long_menu.view(5)

    assert len(lines) == 5
    assert lines[selected] == "G"


def test_multi_step_down_puts_selection_last(long_menu):
    long_menu.rotate(6)

    assert long_menu.view(5)[1] == 4


def test_multi_step_up_keeps_selection_visible(long_menu):
    long_menu.rotate(7)
    long_menu.view(5)
    long_menu.rotate(-6)

    assert long_menu.view(5) == (["B", "C", "D", "E", "F"], 0)


def test_selection_visible_after_every_single_rotation(long_menu):
    for steps in [1, 1, 3, -2, 5, -7, 2, 4, -1, 8, -3]:
        long_menu.rotate(steps)
        lines, selected = long_menu.view(5)

        assert len(lines) == 5
        assert 0 <= selected < 5
        assert lines[selected] == long_menu.selected


def test_window_is_contiguous(long_menu):
    long_menu.rotate(6)
    lines, _ = long_menu.view(5)

    start = MANY.index(lines[0])
    assert lines == MANY[start:start + 5]


def test_setting_index_directly_makes_selection_visible(long_menu):
    long_menu.view(5)
    long_menu.index = 7

    assert long_menu.view(5) == (["D", "E", "F", "G", "H"], 4)


def test_setting_index_directly_to_visible_entry_keeps_window(long_menu):
    long_menu.view(5)
    long_menu.index = 2

    assert long_menu.view(5) == (["A", "B", "C", "D", "E"], 2)


def test_setting_index_before_first_view_call(long_menu):
    long_menu.index = 6
    lines, selected = long_menu.view(5)

    assert lines[selected] == "G"


def test_capacity_of_one_shows_only_selection(long_menu):
    long_menu.rotate(3)

    assert long_menu.view(1) == (["D"], 0)
