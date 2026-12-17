import logging

import pytest

from ui.record_trigger import RecordTrigger


class FakeRecorder:
    def __init__(self, state = "idle", error = None):
        self.state = state
        self.calls = []
        self.error = error

    def _call(self, name):
        self.calls.append(name)
        if self.error:
            raise self.error

    def take_photo(self):
        self._call("take_photo")

    def start_video(self):
        self._call("start_video")

    def stop_video(self):
        self._call("stop_video")


class FakeTimer:
    created = []

    def __init__(self, interval, callback):
        self.interval = interval
        self.callback = callback
        self.started = False
        self.cancelled = False
        FakeTimer.created.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def fire(self):
        self.callback()


@pytest.fixture(autouse = True)
def reset_timers():
    FakeTimer.created = []
    yield
    FakeTimer.created = []


def make(state = "idle", hold_ms = 500, error = None):
    recorder = FakeRecorder(state = state, error = error)
    trigger = RecordTrigger(recorder, hold_ms = hold_ms, timer = FakeTimer)
    return trigger, recorder


def test_idle_press_starts_timer_without_recorder_call():
    trigger, recorder = make()
    trigger.on_state(True)
    assert len(FakeTimer.created) == 1
    timer = FakeTimer.created[0]
    assert timer.interval == pytest.approx(0.5)
    assert timer.started
    assert not timer.cancelled
    assert recorder.calls == []


def test_hold_ms_is_configurable():
    trigger, _ = make(hold_ms = 800)
    trigger.on_state(True)
    assert FakeTimer.created[0].interval == pytest.approx(0.8)


def test_short_press_takes_photo_and_cancels_timer():
    trigger, recorder = make()
    trigger.on_state(True)
    trigger.on_state(False)
    assert FakeTimer.created[0].cancelled
    assert recorder.calls == ["take_photo"]


def test_long_press_starts_video_once_and_release_does_nothing():
    trigger, recorder = make()
    trigger.on_state(True)
    FakeTimer.created[0].fire()
    assert recorder.calls == ["start_video"]
    trigger.on_state(False)
    assert recorder.calls == ["start_video"]


def test_video_running_press_stops_immediately_without_timer():
    trigger, recorder = make(state = "video")
    trigger.on_state(True)
    assert recorder.calls == ["stop_video"]
    assert FakeTimer.created == []
    trigger.on_state(False)
    assert recorder.calls == ["stop_video"]


def test_photo_running_press_and_release_are_ignored():
    trigger, recorder = make(state = "photo")
    trigger.on_state(True)
    trigger.on_state(False)
    assert recorder.calls == []
    assert FakeTimer.created == []


def test_second_press_without_release_starts_new_gesture():
    trigger, recorder = make()
    trigger.on_state(True)
    trigger.on_state(True)
    assert len(FakeTimer.created) == 2
    assert FakeTimer.created[0].cancelled
    assert not FakeTimer.created[1].cancelled
    assert recorder.calls == []
    trigger.on_state(False)
    assert recorder.calls == ["take_photo"]


def test_stale_timer_of_replaced_press_does_nothing():
    trigger, recorder = make()
    trigger.on_state(True)
    trigger.on_state(True)
    FakeTimer.created[0].fire()
    assert recorder.calls == []
    FakeTimer.created[1].fire()
    assert recorder.calls == ["start_video"]


def test_second_press_during_video_stops_it():
    trigger, recorder = make()
    trigger.on_state(True)
    FakeTimer.created[0].fire()
    assert recorder.calls == ["start_video"]
    recorder.state = "video"
    trigger.on_state(True)
    assert recorder.calls == ["start_video", "stop_video"]
    assert len(FakeTimer.created) == 1
    trigger.on_state(False)
    assert recorder.calls == ["start_video", "stop_video"]


def test_second_press_with_video_state_cancels_old_timer_and_stops():
    trigger, recorder = make()
    trigger.on_state(True)
    recorder.state = "video"
    trigger.on_state(True)
    assert FakeTimer.created[0].cancelled
    assert recorder.calls == ["stop_video"]
    FakeTimer.created[0].fire()
    assert recorder.calls == ["stop_video"]


@pytest.mark.parametrize("hold_ms", [500, 1])
def test_valid_hold_ms_is_accepted(hold_ms):
    make(hold_ms = hold_ms)


@pytest.mark.parametrize("hold_ms", [0, -5, "500", 1.5, True, None])
def test_invalid_hold_ms_raises_value_error(hold_ms):
    with pytest.raises(ValueError):
        RecordTrigger(FakeRecorder(), hold_ms = hold_ms, timer = FakeTimer)


def test_release_without_press_is_ignored():
    trigger, recorder = make()
    trigger.on_state(False)
    assert recorder.calls == []
    assert FakeTimer.created == []


def test_stale_timer_after_release_does_nothing():
    trigger, recorder = make()
    trigger.on_state(True)
    trigger.on_state(False)
    FakeTimer.created[0].fire()
    assert recorder.calls == ["take_photo"]


def test_timer_fires_twice_starts_video_once():
    trigger, recorder = make()
    trigger.on_state(True)
    FakeTimer.created[0].fire()
    FakeTimer.created[0].fire()
    assert recorder.calls == ["start_video"]


def test_stale_timer_from_earlier_press_does_not_affect_next_press():
    trigger, recorder = make()
    trigger.on_state(True)
    trigger.on_state(False)
    recorder.calls.clear()
    trigger.on_state(True)
    FakeTimer.created[0].fire()
    assert recorder.calls == []
    FakeTimer.created[1].fire()
    assert recorder.calls == ["start_video"]


def test_ready_for_next_gesture_after_photo_video_stop():
    trigger, recorder = make()
    trigger.on_state(True)
    trigger.on_state(False)
    assert recorder.calls == ["take_photo"]

    trigger.on_state(True)
    FakeTimer.created[1].fire()
    trigger.on_state(False)
    assert recorder.calls == ["take_photo", "start_video"]

    recorder.state = "video"
    trigger.on_state(True)
    trigger.on_state(False)
    assert recorder.calls == ["take_photo", "start_video", "stop_video"]
    assert len(FakeTimer.created) == 2


def test_state_is_read_at_press_time():
    trigger, recorder = make()
    recorder.state = "video"
    trigger.on_state(True)
    assert recorder.calls == ["stop_video"]


def test_close_cancels_pending_timer():
    trigger, _ = make()
    trigger.on_state(True)
    trigger.close()
    assert FakeTimer.created[0].cancelled


def test_close_without_pending_timer_is_safe():
    trigger, _ = make()
    trigger.close()


def test_on_state_after_close_does_nothing():
    trigger, recorder = make()
    trigger.close()
    trigger.on_state(True)
    trigger.on_state(False)
    assert recorder.calls == []
    assert FakeTimer.created == []


def test_timer_firing_after_close_does_nothing():
    trigger, recorder = make()
    trigger.on_state(True)
    trigger.close()
    FakeTimer.created[0].fire()
    assert recorder.calls == []


@pytest.mark.parametrize("error", [RuntimeError("boom"), OSError("redis down")])
def test_photo_error_is_logged_and_not_raised(caplog, error):
    trigger, recorder = make(error = error)
    trigger.on_state(True)
    with caplog.at_level(logging.ERROR):
        trigger.on_state(False)
    assert recorder.calls == ["take_photo"]
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_start_video_error_in_timer_is_logged_and_not_raised(caplog):
    trigger, recorder = make(error = RuntimeError("boom"))
    trigger.on_state(True)
    with caplog.at_level(logging.ERROR):
        FakeTimer.created[0].fire()
    assert recorder.calls == ["start_video"]
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_stop_video_error_is_logged_and_not_raised(caplog):
    trigger, recorder = make(state = "video", error = RuntimeError("boom"))
    with caplog.at_level(logging.ERROR):
        trigger.on_state(True)
    assert recorder.calls == ["stop_video"]
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_trigger_stays_usable_after_error():
    trigger, recorder = make(error = RuntimeError("boom"))
    trigger.on_state(True)
    trigger.on_state(False)
    recorder.error = None
    recorder.calls.clear()
    trigger.on_state(True)
    trigger.on_state(False)
    assert recorder.calls == ["take_photo"]


def test_trigger_stays_usable_after_error_in_timer():
    trigger, recorder = make(error = RuntimeError("boom"))
    trigger.on_state(True)
    FakeTimer.created[0].fire()
    trigger.on_state(False)
    recorder.error = None
    recorder.calls.clear()
    trigger.on_state(True)
    trigger.on_state(False)
    assert recorder.calls == ["take_photo"]


def test_held_is_false_initially():
    trigger, _ = make()
    assert trigger.held is False


def test_held_is_true_between_press_and_release():
    trigger, _ = make()
    trigger.on_state(True)
    assert trigger.held is True
    trigger.on_state(False)
    assert trigger.held is False


def test_held_stays_true_after_long_press_fires():
    trigger, _ = make()
    trigger.on_state(True)
    FakeTimer.created[0].fire()
    assert trigger.held is True
    trigger.on_state(False)
    assert trigger.held is False


def test_held_is_true_while_video_press_is_down():
    trigger, recorder = make(state = "video")
    trigger.on_state(True)
    assert trigger.held is True
    trigger.on_state(False)
    assert trigger.held is False


def test_held_is_true_while_photo_press_is_down():
    trigger, _ = make(state = "photo")
    trigger.on_state(True)
    assert trigger.held is True
    trigger.on_state(False)
    assert trigger.held is False


def test_held_stays_true_on_repeated_press():
    trigger, _ = make()
    trigger.on_state(True)
    trigger.on_state(True)
    assert trigger.held is True


def test_held_ignores_release_without_press():
    trigger, _ = make()
    trigger.on_state(False)
    assert trigger.held is False


def test_held_is_false_after_close():
    trigger, _ = make()
    trigger.on_state(True)
    trigger.close()
    assert trigger.held is False


def test_held_stays_false_for_press_after_close():
    trigger, _ = make()
    trigger.close()
    trigger.on_state(True)
    assert trigger.held is False


def test_held_is_read_only():
    trigger, _ = make()
    with pytest.raises(AttributeError):
        trigger.held = True
