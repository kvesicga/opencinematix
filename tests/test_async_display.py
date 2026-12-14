import logging
import threading

import pytest

from ui.async_display import AsyncDisplay

TIMEOUT = 2


class FakeSurface:
    capacity = 7

    def __init__(self, block_first = False, fail_first = None, fail_lines = None):
        self.drawn = []
        self.selected = []
        self.actions = []
        self.fail_lines = fail_lines
        self.attempts = 0
        self.clears = 0
        self.closes = 0
        self.gate = threading.Event()
        self.started = threading.Event()
        self.cleared = threading.Event()
        self.block_first = block_first
        self.fail_first = fail_first
        self.cond = threading.Condition()
        if not block_first:
            self.gate.set()

    def show(self, lines, selected = None):
        with self.cond:
            self.attempts += 1
            attempt = self.attempts
        self.started.set()
        if self.block_first and attempt == 1:
            self.gate.wait(TIMEOUT)
        if self.fail_first is not None and attempt == 1:
            raise self.fail_first
        if self.fail_lines is not None and list(lines) == self.fail_lines:
            self.fail_lines = None
            raise OSError("i2c")
        with self.cond:
            self.drawn.append(list(lines))
            self.selected.append(selected)
            self.actions.append(("show", list(lines)))
            self.cond.notify_all()

    def clear(self):
        self.clears += 1
        self.actions.append(("clear",))
        self.cleared.set()

    def close(self):
        self.closes += 1

    def wait_draws(self, count, timeout = TIMEOUT):
        with self.cond:
            return self.cond.wait_for(lambda: len(self.drawn) >= count, timeout)

    def wait_attempts(self, count, timeout = TIMEOUT):
        with self.cond:
            return self.cond.wait_for(lambda: self.attempts >= count, timeout)


@pytest.fixture
def make():
    created = []

    def factory(**kwargs):
        surface = FakeSurface(**kwargs)
        display = AsyncDisplay(surface)
        created.append((surface, display))
        return surface, display

    yield factory
    for surface, display in created:
        surface.gate.set()
        display.close()


def test_capacity_follows_surface(make):
    surface, display = make()
    assert display.capacity == surface.capacity == 7


def test_show_returns_while_surface_blocks(make):
    surface, display = make(block_first = True)
    done = threading.Event()

    def call():
        display.show(["a"])
        display.show(["b"])
        done.set()

    threading.Thread(target = call, daemon = True).start()
    assert done.wait(0.2)


def test_worker_draws_shown_lines(make):
    surface, display = make()
    display.show(["a", "b"])
    assert surface.wait_draws(1)
    assert surface.drawn == [["a", "b"]]


def test_intermediate_lines_are_coalesced(make):
    surface, display = make(block_first = True)
    display.show(["A"])
    assert surface.started.wait(TIMEOUT)
    display.show(["B"])
    display.show(["C"])
    display.show(["D"])
    surface.gate.set()
    assert surface.wait_draws(2)
    display.close()
    assert surface.drawn == [["A"], ["D"]]


def test_unchanged_lines_are_not_redrawn(make):
    surface, display = make()
    display.show(["A"])
    assert surface.wait_draws(1)
    display.show(["A"])
    assert not surface.wait_draws(2, 0.3)
    assert surface.attempts == 1


def test_changed_lines_after_unchanged_are_drawn(make):
    surface, display = make()
    display.show(["A"])
    assert surface.wait_draws(1)
    display.show(["A"])
    display.show(["B"])
    assert surface.wait_draws(2)
    assert surface.drawn == [["A"], ["B"]]


def test_lines_are_copied(make):
    surface, display = make(block_first = True)
    display.show(["first"])
    assert surface.started.wait(TIMEOUT)
    lines = ["x", "y"]
    display.show(lines)
    lines[0] = "mutated"
    lines.append("extra")
    surface.gate.set()
    assert surface.wait_draws(2)
    assert surface.drawn[1] == ["x", "y"]


def test_draw_error_is_logged_and_worker_continues(make, caplog):
    error = OSError("i2c")
    surface, display = make(fail_first = error)
    with caplog.at_level(logging.ERROR, logger = "ui.async_display"):
        display.show(["A"])
        assert surface.wait_attempts(1)
        display.show(["B"])
        assert surface.wait_draws(1)
        display.close()
    records = [r for r in caplog.records if r.name == "ui.async_display"]
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR
    assert records[0].exc_info[1] is error
    assert surface.drawn == [["B"]]


def test_failed_draw_does_not_count_as_shown(make):
    surface, display = make(fail_first = OSError("i2c"))
    display.show(["A"])
    assert surface.wait_attempts(1)
    display.show(["A"])
    assert surface.wait_draws(1)
    assert surface.drawn == [["A"]]


def test_worker_is_daemon_thread(make):
    before = set(threading.enumerate())
    surface, display = make()
    display.show(["a"])
    assert surface.wait_draws(1)
    new = set(threading.enumerate()) - before
    assert len(new) == 1
    assert next(iter(new)).daemon


def test_close_stops_worker(make):
    before = set(threading.enumerate())
    surface, display = make()
    display.show(["a"])
    assert surface.wait_draws(1)
    workers = set(threading.enumerate()) - before
    display.close()
    for worker in workers:
        worker.join(TIMEOUT)
        assert not worker.is_alive()


def test_close_is_idempotent(make):
    surface, display = make()
    display.close()
    display.close()


def test_show_after_close_does_nothing(make):
    surface, display = make()
    display.close()
    display.show(["late"])
    assert not surface.wait_draws(1, 0.2)
    assert surface.drawn == []


def test_close_does_not_close_surface(make):
    surface, display = make()
    display.show(["a"])
    assert surface.wait_draws(1)
    display.close()
    assert surface.closes == 0


def test_clear_is_forwarded_synchronously(make):
    surface, display = make()
    display.clear()
    assert surface.clears == 1


def test_clear_waits_for_draw_in_progress(make):
    surface, display = make(block_first = True)
    display.show(["A"])
    assert surface.started.wait(TIMEOUT)
    thread = threading.Thread(target = display.clear, daemon = True)
    thread.start()
    assert not surface.cleared.wait(0.2)
    surface.gate.set()
    assert surface.cleared.wait(TIMEOUT)
    thread.join(TIMEOUT)


def test_failed_draw_resets_shown_state(make):
    surface, display = make(fail_lines = ["B"])
    display.show(["A"])
    assert surface.wait_draws(1)
    display.show(["B"])
    assert surface.wait_attempts(2)
    display.show(["A"])
    assert surface.wait_draws(2)
    assert surface.drawn == [["A"], ["A"]]


def test_clear_drops_pending_frame(make):
    surface, display = make(block_first = True)
    display.show(["A"])
    assert surface.started.wait(TIMEOUT)
    display.show(["B"])
    thread = threading.Thread(target = display.clear, daemon = True)
    thread.start()
    thread.join(0.2)
    assert thread.is_alive()
    surface.gate.set()
    assert surface.cleared.wait(TIMEOUT)
    thread.join(TIMEOUT)
    assert not surface.wait_draws(2, 0.3)
    assert ["B"] not in surface.drawn
    assert surface.actions[-1] == ("clear",)


def test_selected_is_passed_to_surface(make):
    surface, display = make()
    display.show(["a", "b"], 1)
    assert surface.wait_draws(1)
    assert surface.drawn == [["a", "b"]]
    assert surface.selected == [1]


def test_selected_defaults_to_none(make):
    surface, display = make()
    display.show(["a"])
    assert surface.wait_draws(1)
    assert surface.selected == [None]


def test_same_lines_with_different_selected_are_redrawn(make):
    surface, display = make()
    display.show(["a", "b"], 0)
    assert surface.wait_draws(1)
    display.show(["a", "b"], 1)
    assert surface.wait_draws(2)
    assert surface.selected == [0, 1]


def test_selected_changing_to_none_is_redrawn(make):
    surface, display = make()
    display.show(["a"], 0)
    assert surface.wait_draws(1)
    display.show(["a"], None)
    assert surface.wait_draws(2)
    assert surface.selected == [0, None]


def test_same_lines_and_selected_are_not_redrawn(make):
    surface, display = make()
    display.show(["a", "b"], 1)
    assert surface.wait_draws(1)
    display.show(["a", "b"], 1)
    assert not surface.wait_draws(2, 0.3)
    assert surface.attempts == 1


def test_coalescing_keeps_latest_selected(make):
    surface, display = make(block_first = True)
    display.show(["A"], 0)
    assert surface.started.wait(TIMEOUT)
    display.show(["A"], 1)
    display.show(["A"], 2)
    surface.gate.set()
    assert surface.wait_draws(2)
    display.close()
    assert surface.drawn == [["A"], ["A"]]
    assert surface.selected == [0, 2]


def test_selected_only_change_after_blocked_draw_is_drawn(make):
    surface, display = make(block_first = True)
    display.show(["A"], 0)
    assert surface.started.wait(TIMEOUT)
    display.show(["A"], 1)
    surface.gate.set()
    assert surface.wait_draws(2)
    assert surface.selected == [0, 1]


def test_failed_draw_with_selected_is_retried(make):
    surface, display = make(fail_first = OSError("i2c"))
    display.show(["A"], 1)
    assert surface.wait_attempts(1)
    display.show(["A"], 1)
    assert surface.wait_draws(1)
    assert surface.selected == [1]


def test_tuple_selected_is_passed_to_surface_unchanged(make):
    surface, display = make()
    display.show(["a", "b", "c"], (0, 2))
    assert surface.wait_draws(1)
    assert surface.selected == [(0, 2)]
    assert isinstance(surface.selected[0], tuple)


def test_same_lines_and_tuple_are_not_redrawn(make):
    surface, display = make()
    display.show(["a", "b", "c"], (0, 2))
    assert surface.wait_draws(1)
    display.show(["a", "b", "c"], (0, 2))
    assert not surface.wait_draws(2, 0.3)
    assert surface.attempts == 1


def test_same_lines_with_different_tuple_are_redrawn(make):
    surface, display = make()
    display.show(["a", "b", "c"], (0, 2))
    assert surface.wait_draws(1)
    display.show(["a", "b", "c"], (0, 1))
    assert surface.wait_draws(2)
    assert surface.selected == [(0, 2), (0, 1)]


def test_tuple_to_int_and_back_is_redrawn(make):
    surface, display = make()
    display.show(["a", "b"], (0,))
    assert surface.wait_draws(1)
    display.show(["a", "b"], 0)
    assert surface.wait_draws(2)
    display.show(["a", "b"], ())
    assert surface.wait_draws(3)
    assert surface.selected == [(0,), 0, ()]
