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


MANY = ["A", "B", "C", "D", "E", "F", "G", "H"]


@pytest.fixture
def long_menu():
    return Menu(MANY)


def selected_line(lines):
    marked = [line for line in lines if line.startswith("> ")]
    assert len(marked) == 1
    return marked[0]


def test_lines_without_capacity_return_everything(long_menu):
    assert len(long_menu.lines()) == len(MANY)


def test_lines_none_capacity_returns_everything(long_menu):
    assert long_menu.lines(None) == long_menu.lines()


def test_capacity_limits_line_count(long_menu):
    assert len(long_menu.lines(5)) == 5


def test_window_starts_at_top(long_menu):
    assert long_menu.lines(5) == ["> A", "  B", "  C", "  D", "  E"]


def test_window_stays_while_selection_inside(long_menu):
    long_menu.lines(5)
    long_menu.rotate(4)

    assert long_menu.lines(5) == ["  A", "  B", "  C", "  D", "> E"]


def test_window_shifts_when_moving_past_bottom(long_menu):
    for _ in range(5):
        long_menu.rotate(1)
        lines = long_menu.lines(5)

    assert lines == ["  B", "  C", "  D", "  E", "> F"]


def test_window_does_not_move_when_moving_back_inside(long_menu):
    for _ in range(5):
        long_menu.rotate(1)
        long_menu.lines(5)
    long_menu.rotate(-2)

    assert long_menu.lines(5) == ["  B", "  C", "  D", "> E", "  F"]


def test_window_shifts_when_moving_past_top(long_menu):
    for _ in range(7):
        long_menu.rotate(1)
        long_menu.lines(5)
    for _ in range(5):
        long_menu.rotate(-1)
        lines = long_menu.lines(5)

    assert lines == ["> C", "  D", "  E", "  F", "  G"]


def test_wrap_forward_shows_window_at_top(long_menu):
    for _ in range(len(MANY) - 1):
        long_menu.rotate(1)
        long_menu.lines(5)
    long_menu.rotate(1)

    assert long_menu.lines(5) == ["> A", "  B", "  C", "  D", "  E"]


def test_wrap_backward_shows_window_at_bottom(long_menu):
    long_menu.lines(5)
    long_menu.rotate(-1)

    assert long_menu.lines(5) == ["  D", "  E", "  F", "  G", "> H"]


def test_fewer_entries_than_capacity_show_all(menu):
    assert menu.lines(10) == ["> ISO", "  SHUTTER", "  FPS", "  WB"]


def test_entries_equal_to_capacity_show_all(menu):
    menu.rotate(3)

    assert menu.lines(4) == ["  ISO", "  SHUTTER", "  FPS", "> WB"]


def test_multi_step_down_keeps_selection_visible(long_menu):
    long_menu.rotate(6)
    lines = long_menu.lines(5)

    assert len(lines) == 5
    assert selected_line(lines) == "> G"


def test_multi_step_down_puts_selection_last(long_menu):
    long_menu.rotate(6)

    assert long_menu.lines(5)[-1] == "> G"


def test_multi_step_up_keeps_selection_visible(long_menu):
    long_menu.rotate(7)
    long_menu.lines(5)
    long_menu.rotate(-6)
    lines = long_menu.lines(5)

    assert lines == ["> B", "  C", "  D", "  E", "  F"]


def test_selection_visible_after_every_single_rotation(long_menu):
    for steps in [1, 1, 3, -2, 5, -7, 2, 4, -1, 8, -3]:
        long_menu.rotate(steps)
        lines = long_menu.lines(5)

        assert len(lines) == 5
        assert selected_line(lines) == "> " + long_menu.selected


def test_window_is_contiguous(long_menu):
    long_menu.rotate(6)
    stripped = [line[2:] for line in long_menu.lines(5)]

    start = MANY.index(stripped[0])
    assert stripped == MANY[start:start + 5]


def test_setting_index_directly_makes_selection_visible(long_menu):
    long_menu.lines(5)
    long_menu.index = 7

    assert long_menu.lines(5) == ["  D", "  E", "  F", "  G", "> H"]


def test_setting_index_directly_to_visible_entry_keeps_window(long_menu):
    long_menu.lines(5)
    long_menu.index = 2

    assert long_menu.lines(5) == ["  A", "  B", "> C", "  D", "  E"]


def test_setting_index_before_first_lines_call(long_menu):
    long_menu.index = 6

    assert selected_line(long_menu.lines(5)) == "> G"


def test_capacity_of_one_shows_only_selection(long_menu):
    long_menu.rotate(3)

    assert long_menu.lines(1) == ["> D"]
