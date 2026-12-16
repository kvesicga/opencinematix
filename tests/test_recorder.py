import logging
import threading

import pytest

from control import recorder as recorder_module
from control.recorder import Recorder

JOIN_TIMEOUT = 2.0


class FakeCamera:
    def __init__(self, recording = None, get_error = None):
        self.recording = recording
        self.get_error = get_error
        self.set_error = None
        self.sets = []

    def get(self, parameter):
        assert parameter == "is_recording"
        if self.get_error:
            raise self.get_error
        return self.recording

    def set(self, parameter, value):
        assert parameter == "is_recording"
        if self.set_error:
            raise self.set_error
        self.sets.append(value)
        self.recording = value


class FakeClock:
    def __init__(self, now = 100.0):
        self.now = now

    def __call__(self):
        return self.now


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


@pytest.fixture(autouse = True)
def reset_timers():
    FakeTimer.created = []


@pytest.fixture
def camera():
    return FakeCamera()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def recorder(camera, clock):
    return Recorder(camera, clock = clock, timer = FakeTimer)


def stats(framerate = 60.0):
    return {"framerate": framerate}


def photo_in_progress(recorder):
    recorder.take_photo()
    return FakeTimer.created[-1]


def photo_started(recorder, framerate = 60.0):
    no_stats = photo_in_progress(recorder)
    recorder.handle_stats(stats(framerate))
    return no_stats, FakeTimer.created[-1]


def photo_running(recorder, framerate = 60.0):
    no_stats, start = photo_started(recorder, framerate)
    start.callback()
    return no_stats, FakeTimer.created[-1]


class TestConstants:
    def test_state_constants(self):
        assert recorder_module.IDLE == "idle"
        assert recorder_module.PHOTO == "photo"
        assert recorder_module.VIDEO == "video"

    def test_photo_offset_constants(self):
        assert recorder_module.PHOTO_START_PERIODS == 0.5
        assert recorder_module.PHOTO_STOP_PERIODS == 1.5

    def test_frames_per_photo_is_removed(self):
        assert not hasattr(recorder_module, "FRAMES_PER_PHOTO")

    def test_state_uses_constants(self, recorder):
        assert recorder.state == recorder_module.IDLE
        recorder.start_video()
        assert recorder.state == recorder_module.VIDEO
        recorder.stop_video()
        recorder.take_photo()
        assert recorder.state == recorder_module.PHOTO


class TestStartup:
    def test_idle_when_not_recording(self, recorder):
        assert recorder.state == "idle"
        assert recorder.elapsed() is None

    @pytest.mark.parametrize("value", [None, False, 0])
    def test_idle_for_falsy_values(self, clock, value):
        recorder = Recorder(FakeCamera(recording = value), clock = clock, timer = FakeTimer)

        assert recorder.state == "idle"

    def test_video_when_already_recording(self, clock):
        recorder = Recorder(FakeCamera(recording = True), clock = clock, timer = FakeTimer)

        assert recorder.state == "video"

    def test_startup_video_is_timed_from_construction(self, clock):
        recorder = Recorder(FakeCamera(recording = True), clock = clock, timer = FakeTimer)

        clock.now += 12.5

        assert recorder.elapsed() == pytest.approx(12.5)

    def test_get_error_is_logged_and_idle(self, clock, caplog):
        camera = FakeCamera(get_error = RuntimeError("redis down"))

        with caplog.at_level(logging.DEBUG):
            recorder = Recorder(camera, clock = clock, timer = FakeTimer)

        assert recorder.state == "idle"
        assert caplog.records

    def test_constructor_does_not_set(self, camera, clock):
        Recorder(camera, clock = clock, timer = FakeTimer)

        assert camera.sets == []


class TestVideo:
    def test_start_video(self, recorder, camera):
        recorder.start_video()

        assert recorder.state == "video"
        assert camera.sets == [True]

    def test_stop_video(self, recorder, camera):
        recorder.start_video()
        recorder.stop_video()

        assert recorder.state == "idle"
        assert camera.sets == [True, False]

    def test_elapsed_while_video(self, recorder, clock):
        recorder.start_video()
        clock.now += 65.0

        assert recorder.elapsed() == pytest.approx(65.0)

    def test_elapsed_none_after_stop(self, recorder, clock):
        recorder.start_video()
        clock.now += 5
        recorder.stop_video()

        assert recorder.elapsed() is None

    def test_elapsed_restarts_with_new_video(self, recorder, clock):
        recorder.start_video()
        clock.now += 30
        recorder.stop_video()
        clock.now += 10
        recorder.start_video()
        clock.now += 2

        assert recorder.elapsed() == pytest.approx(2)

    def test_start_video_twice_is_ignored(self, recorder, camera, clock):
        recorder.start_video()
        clock.now += 10
        recorder.start_video()

        assert camera.sets == [True]
        assert recorder.elapsed() == pytest.approx(10)

    def test_stop_video_when_idle_is_ignored(self, recorder, camera):
        recorder.stop_video()

        assert recorder.state == "idle"
        assert camera.sets == []

    def test_start_video_while_photo_waits_is_ignored(self, recorder, camera):
        photo_in_progress(recorder)
        recorder.start_video()

        assert recorder.state == "photo"
        assert camera.sets == []

    def test_stop_video_while_photo_waits_is_ignored(self, recorder, camera):
        photo_in_progress(recorder)
        recorder.stop_video()

        assert recorder.state == "photo"
        assert camera.sets == []

    def test_start_video_during_running_photo_is_ignored(self, recorder, camera):
        photo_running(recorder)
        recorder.start_video()

        assert recorder.state == "photo"
        assert camera.sets == [True]

    def test_stop_video_during_running_photo_is_ignored(self, recorder, camera):
        photo_running(recorder)
        recorder.stop_video()

        assert recorder.state == "photo"
        assert camera.sets == [True]

    def test_start_video_error_keeps_idle(self, recorder, camera, caplog):
        camera.set_error = RuntimeError("boom")

        with caplog.at_level(logging.ERROR):
            recorder.start_video()

        assert recorder.state == "idle"
        assert recorder.elapsed() is None
        assert any(r.exc_info for r in caplog.records)

    def test_stop_video_error_keeps_video(self, recorder, camera, caplog):
        recorder.start_video()
        camera.set_error = RuntimeError("boom")

        with caplog.at_level(logging.ERROR):
            recorder.stop_video()

        assert recorder.state == "video"
        assert any(r.exc_info for r in caplog.records)


class TestPhotoStart:
    def test_take_photo_waits_without_camera_set(self, recorder, camera):
        recorder.take_photo()

        assert recorder.state == "photo"
        assert camera.sets == []

    def test_no_stats_timer_armed_with_default_timeout(self, recorder):
        timer = photo_in_progress(recorder)

        assert len(FakeTimer.created) == 1
        assert timer.interval == 1.0
        assert timer.started

    def test_custom_stats_timeout(self, camera, clock):
        recorder = Recorder(camera, clock = clock, timer = FakeTimer, stats_timeout = 0.75)
        recorder.take_photo()

        assert FakeTimer.created[0].interval == 0.75

    def test_photo_timeout_argument_is_removed(self, camera, clock):
        with pytest.raises(TypeError):
            Recorder(camera, clock = clock, timer = FakeTimer, photo_timeout = 0.75)

    def test_elapsed_none_during_photo(self, recorder):
        recorder.take_photo()

        assert recorder.elapsed() is None

    def test_take_photo_while_waiting_is_ignored(self, recorder, camera):
        photo_in_progress(recorder)
        recorder.take_photo()

        assert camera.sets == []
        assert len(FakeTimer.created) == 1

    def test_take_photo_during_running_photo_is_ignored(self, recorder, camera):
        photo_running(recorder)
        recorder.take_photo()

        assert camera.sets == [True]
        assert len(FakeTimer.created) == 3

    def test_take_photo_during_video_is_ignored(self, recorder, camera):
        recorder.start_video()
        recorder.take_photo()

        assert recorder.state == "video"
        assert camera.sets == [True]
        assert FakeTimer.created == []

    def test_stats_before_take_photo_are_not_remembered(self, recorder, camera):
        recorder.handle_stats(stats(60.0))
        recorder.take_photo()

        assert recorder.state == "photo"
        assert camera.sets == []


class TestPhotoStats:
    def test_stats_arm_start_timer_without_camera_write(self, recorder, camera):
        no_stats, start = photo_started(recorder, framerate = 60.0)

        assert recorder.state == "photo"
        assert camera.sets == []
        assert no_stats.cancelled
        assert len(FakeTimer.created) == 2
        assert start.interval == pytest.approx(0.5 / 60.0)
        assert start.started
        assert not start.cancelled

    def test_start_timer_sets_recording_and_arms_stop_timer(self, recorder, camera):
        _, start = photo_started(recorder, framerate = 60.0)
        start.callback()

        assert recorder.state == "photo"
        assert camera.sets == [True]
        assert len(FakeTimer.created) == 3
        stop = FakeTimer.created[-1]
        assert stop.interval == pytest.approx(0.025)
        assert stop.started
        assert not stop.cancelled

    def test_start_interval_for_24_fps(self, recorder):
        _, start = photo_started(recorder, framerate = 24.0)

        assert start.interval == pytest.approx(1 / 48)

    def test_stop_at_one_and_a_half_periods_for_24_fps(self, recorder):
        _, stop = photo_running(recorder, framerate = 24.0)

        assert stop.interval == pytest.approx(0.0625)

    def test_stop_delay_is_measured_from_stats_time(self, recorder, clock):
        _, start = photo_started(recorder, framerate = 60.0)
        clock.now += 0.002
        start.callback()

        assert FakeTimer.created[-1].interval == pytest.approx(0.025 - 0.002)

    def test_time_inside_start_write_does_not_shift_stop(self, recorder, camera, clock):
        _, start = photo_started(recorder, framerate = 60.0)
        write = camera.set

        def slow_set(parameter, value):
            clock.now += 0.004
            write(parameter, value)

        camera.set = slow_set
        clock.now += 0.001
        start.callback()

        assert camera.sets == [True]
        assert FakeTimer.created[-1].interval == pytest.approx(0.025 - 0.005)

    def test_stop_delay_uses_stats_time_not_photo_start(self, recorder, clock):
        photo_in_progress(recorder)
        clock.now += 0.5
        recorder.handle_stats(stats(60.0))
        clock.now += 0.003
        FakeTimer.created[-1].callback()

        assert FakeTimer.created[-1].interval == pytest.approx(0.025 - 0.003)

    def test_stop_delay_is_never_negative(self, recorder, camera, clock):
        _, start = photo_started(recorder, framerate = 60.0)
        clock.now += 1.0
        start.callback()

        assert camera.sets == [True]
        assert FakeTimer.created[-1].interval == 0

    def test_integer_framerate_is_accepted(self, recorder, camera):
        _, start = photo_started(recorder, framerate = 30)

        assert start.interval == pytest.approx(0.5 / 30)

        start.callback()

        assert camera.sets == [True]
        assert FakeTimer.created[-1].interval == pytest.approx(0.05)

    @pytest.mark.parametrize("data", [
        {},
        {"frameCount": 3},
        {"framerate": None},
        {"framerate": "60"},
        {"framerate": 0},
        {"framerate": 0.0},
        {"framerate": -24.0},
        {"framerate": True},
        {"framerate": False},
    ])
    def test_message_without_positive_framerate_is_skipped(self, recorder, camera, data):
        no_stats = photo_in_progress(recorder)
        recorder.handle_stats(data)

        assert recorder.state == "photo"
        assert camera.sets == []
        assert not no_stats.cancelled
        assert len(FakeTimer.created) == 1

    def test_skipped_message_then_valid_message_starts_recording(self, recorder, camera):
        photo_in_progress(recorder)
        recorder.handle_stats({})
        recorder.handle_stats(stats(0))
        recorder.handle_stats(stats(25.0))
        start = FakeTimer.created[-1]

        assert camera.sets == []
        assert start.interval == pytest.approx(0.02)

        start.callback()

        assert camera.sets == [True]
        assert FakeTimer.created[-1].interval == pytest.approx(0.06)

    def test_further_stats_before_start_timer_do_nothing(self, recorder, camera, clock):
        _, start = photo_started(recorder, framerate = 60.0)
        clock.now += 0.001
        recorder.handle_stats(stats(24.0))
        recorder.handle_stats(stats(60.0))

        assert recorder.state == "photo"
        assert camera.sets == []
        assert len(FakeTimer.created) == 2

        start.callback()

        assert FakeTimer.created[-1].interval == pytest.approx(0.025 - 0.001)

    def test_further_stats_during_running_photo_do_nothing(self, recorder, camera):
        photo_running(recorder, framerate = 60.0)
        recorder.handle_stats(stats(24.0))
        recorder.handle_stats(stats(60.0))

        assert recorder.state == "photo"
        assert camera.sets == [True]
        assert len(FakeTimer.created) == 3

    def test_stats_when_idle_do_nothing(self, recorder, camera):
        recorder.handle_stats(stats(60.0))

        assert recorder.state == "idle"
        assert camera.sets == []
        assert FakeTimer.created == []

    def test_stats_during_video_do_nothing(self, recorder, camera):
        recorder.start_video()
        recorder.handle_stats(stats(60.0))

        assert recorder.state == "video"
        assert camera.sets == [True]
        assert FakeTimer.created == []

    def test_set_error_on_start_goes_idle_without_stop_timer(self, recorder, camera, caplog):
        _, start = photo_started(recorder)
        camera.set_error = RuntimeError("boom")

        with caplog.at_level(logging.ERROR):
            start.callback()

        assert recorder.state == "idle"
        assert camera.sets == []
        assert len(FakeTimer.created) == 2
        assert any(r.exc_info for r in caplog.records)

    def test_set_error_on_start_notifies_listeners(self, recorder, camera):
        calls = []
        _, start = photo_started(recorder)
        recorder.add_listener(lambda: calls.append(recorder.state))
        camera.set_error = RuntimeError("boom")

        start.callback()

        assert calls == ["idle"]

    def test_no_stats_timer_after_set_error_does_nothing(self, recorder, camera):
        no_stats, start = photo_started(recorder)
        camera.set_error = RuntimeError("boom")
        start.callback()
        camera.set_error = None
        no_stats.callback()

        assert recorder.state == "idle"
        assert camera.sets == []

    def test_photo_possible_after_set_error(self, recorder, camera):
        _, start = photo_started(recorder)
        camera.set_error = RuntimeError("boom")
        start.callback()
        camera.set_error = None
        photo_running(recorder)

        assert recorder.state == "photo"
        assert camera.sets == [True]

    def test_start_timer_fires_twice_writes_once(self, recorder, camera):
        _, start = photo_started(recorder)
        start.callback()
        start.callback()

        assert camera.sets == [True]
        assert len(FakeTimer.created) == 3


class TestPhotoStop:
    def test_stop_timer_ends_photo(self, recorder, camera):
        _, stop = photo_running(recorder)
        stop.callback()

        assert recorder.state == "idle"
        assert camera.sets == [True, False]
        assert recorder.elapsed() is None

    def test_stop_set_error_goes_to_video_and_logs(self, recorder, camera, caplog):
        _, stop = photo_running(recorder)
        camera.set_error = RuntimeError("boom")

        with caplog.at_level(logging.DEBUG):
            stop.callback()

        assert recorder.state == "video"
        assert any(r.levelno >= logging.ERROR and r.exc_info for r in caplog.records)

    def test_stop_set_error_notifies_listeners(self, recorder, camera):
        calls = []
        _, stop = photo_running(recorder)
        recorder.add_listener(lambda: calls.append(recorder.state))
        camera.set_error = RuntimeError("boom")

        stop.callback()

        assert calls == ["video"]

    def test_stop_set_error_elapsed_counts_from_failure(self, recorder, camera, clock):
        _, stop = photo_running(recorder)
        clock.now += 2.0
        camera.set_error = RuntimeError("boom")
        stop.callback()
        clock.now += 3.5

        assert recorder.elapsed() == pytest.approx(3.5)

    def test_stop_video_after_failed_stop_goes_idle(self, recorder, camera):
        _, stop = photo_running(recorder)
        camera.set_error = RuntimeError("boom")
        stop.callback()
        camera.set_error = None
        recorder.stop_video()

        assert recorder.state == "idle"
        assert camera.sets == [True, False]
        assert recorder.elapsed() is None

    def test_failed_stop_stays_video_when_stop_video_fails_again(self, recorder, camera):
        _, stop = photo_running(recorder)
        camera.set_error = RuntimeError("boom")
        stop.callback()
        recorder.stop_video()

        assert recorder.state == "video"

    def test_stop_timer_fires_twice_stops_once(self, recorder, camera):
        _, stop = photo_running(recorder)
        stop.callback()
        stop.callback()

        assert camera.sets == [True, False]

    def test_second_photo_works_after_first(self, recorder, camera):
        _, first = photo_running(recorder)
        first.callback()
        _, second = photo_running(recorder, framerate = 24.0)

        assert recorder.state == "photo"
        assert second.interval == pytest.approx(0.0625)

        second.callback()

        assert recorder.state == "idle"
        assert camera.sets == [True, False, True, False]

    def test_real_timers_complete_photo(self, camera, clock):
        recorder = Recorder(camera, clock = clock)
        done = threading.Event()
        recorder.add_listener(lambda: done.set() if recorder.state == "idle" else None)
        recorder.take_photo()
        recorder.handle_stats(stats(1000.0))

        assert done.wait(JOIN_TIMEOUT)
        assert camera.sets == [True, False]


class TestPhotoNoStats:
    def test_timeout_without_stats_ends_photo_with_warning(self, recorder, camera, caplog):
        timer = photo_in_progress(recorder)

        with caplog.at_level(logging.WARNING):
            timer.callback()

        assert recorder.state == "idle"
        assert camera.sets == []
        assert any(r.levelno == logging.WARNING for r in caplog.records)

    def test_timeout_notifies_listeners(self, recorder):
        calls = []
        recorder.add_listener(lambda: calls.append(recorder.state))
        timer = photo_in_progress(recorder)
        timer.callback()

        assert calls == ["photo", "idle"]

    def test_timeout_fires_twice_ends_once(self, recorder):
        calls = []
        timer = photo_in_progress(recorder)
        recorder.add_listener(lambda: calls.append(recorder.state))
        timer.callback()
        timer.callback()

        assert calls == ["idle"]

    def test_stale_no_stats_timer_before_start_timer_does_nothing(self, recorder, camera):
        no_stats, start = photo_started(recorder)
        no_stats.callback()

        assert recorder.state == "photo"
        assert camera.sets == []

        start.callback()

        assert camera.sets == [True]

    def test_stale_no_stats_timer_after_stats_does_nothing(self, recorder, camera):
        no_stats, _ = photo_running(recorder)
        no_stats.callback()

        assert recorder.state == "photo"
        assert camera.sets == [True]

    def test_stale_no_stats_timer_after_completed_photo_does_nothing(self, recorder, camera):
        no_stats, stop = photo_running(recorder)
        stop.callback()
        no_stats.callback()

        assert recorder.state == "idle"
        assert camera.sets == [True, False]

    def test_real_timer_ends_photo_without_stats(self, camera, clock):
        recorder = Recorder(camera, clock = clock, stats_timeout = 0.05)
        done = threading.Event()
        recorder.add_listener(lambda: done.set() if recorder.state == "idle" else None)
        recorder.take_photo()

        assert done.wait(JOIN_TIMEOUT)
        assert camera.sets == []


class TestStaleTimers:
    def test_old_stop_timer_does_not_end_new_waiting_photo(self, recorder, camera):
        _, old = photo_running(recorder)
        old.callback()
        recorder.take_photo()
        old.callback()

        assert recorder.state == "photo"
        assert camera.sets == [True, False]

    def test_old_stop_timer_does_not_end_new_running_photo(self, recorder, camera):
        _, old = photo_running(recorder)
        old.callback()
        _, new = photo_running(recorder)
        old.callback()

        assert recorder.state == "photo"
        assert camera.sets == [True, False, True]

    def test_old_no_stats_timer_does_not_end_new_photo(self, recorder, camera):
        old = photo_in_progress(recorder)
        old.callback()
        new = photo_in_progress(recorder)
        old.callback()

        assert recorder.state == "photo"
        assert not new.cancelled

        recorder.handle_stats(stats(60.0))
        FakeTimer.created[-1].callback()

        assert camera.sets == [True]

    def test_old_no_stats_timer_does_not_end_new_running_photo(self, recorder, camera):
        old, stop = photo_running(recorder)
        stop.callback()
        photo_running(recorder)
        old.callback()

        assert recorder.state == "photo"
        assert camera.sets == [True, False, True]

    def test_old_start_timer_does_not_write_for_new_waiting_photo(self, recorder, camera):
        _, old_start = photo_started(recorder)
        old_start.callback()
        FakeTimer.created[-1].callback()
        recorder.take_photo()
        old_start.callback()

        assert recorder.state == "photo"
        assert camera.sets == [True, False]

    def test_old_start_timer_does_not_write_for_new_started_photo(self, recorder, camera):
        _, old_start = photo_started(recorder)
        old_start.callback()
        FakeTimer.created[-1].callback()
        _, new_start = photo_started(recorder)
        old_start.callback()

        assert recorder.state == "photo"
        assert camera.sets == [True, False]
        assert len(FakeTimer.created) == 5

        new_start.callback()

        assert camera.sets == [True, False, True]

    def test_old_stop_timer_does_not_end_started_photo_before_write(self, recorder, camera):
        _, old = photo_running(recorder)
        old.callback()
        _, start = photo_started(recorder)
        old.callback()

        assert recorder.state == "photo"
        assert camera.sets == [True, False]

    def test_start_timer_after_idle_does_nothing(self, recorder, camera):
        _, start = photo_started(recorder)
        start.callback()
        FakeTimer.created[-1].callback()
        start.callback()

        assert recorder.state == "idle"
        assert camera.sets == [True, False]

    def test_stop_timer_after_video_started_does_nothing(self, recorder, camera):
        _, stop = photo_running(recorder)
        stop.callback()
        recorder.start_video()
        stop.callback()

        assert recorder.state == "video"
        assert camera.sets == [True, False, True]

    def test_no_stats_timer_after_video_started_does_nothing(self, recorder, camera):
        old = photo_in_progress(recorder)
        old.callback()
        recorder.start_video()
        old.callback()

        assert recorder.state == "video"
        assert camera.sets == [True]


class TestPhotoRecorded:
    def test_false_initially(self, recorder):
        assert recorder.photo_recorded is False

    def test_false_when_started_in_video(self, clock):
        recorder = Recorder(FakeCamera(recording = True), clock = clock, timer = FakeTimer)

        assert recorder.photo_recorded is False

    def test_is_read_only(self, recorder):
        with pytest.raises(AttributeError):
            recorder.photo_recorded = True

    def test_false_while_waiting_for_stats(self, recorder):
        photo_in_progress(recorder)

        assert recorder.photo_recorded is False

    def test_false_while_waiting_for_start_timer(self, recorder):
        photo_started(recorder)

        assert recorder.photo_recorded is False

    def test_true_once_recording_started(self, recorder):
        photo_running(recorder)

        assert recorder.photo_recorded is True

    def test_true_after_photo_stopped(self, recorder):
        _, stop = photo_running(recorder)
        stop.callback()

        assert recorder.state == "idle"
        assert recorder.photo_recorded is True

    def test_true_after_photo_turned_into_video(self, recorder, camera):
        _, stop = photo_running(recorder)
        camera.set_error = RuntimeError("boom")
        stop.callback()

        assert recorder.state == "video"
        assert recorder.photo_recorded is True

    def test_true_when_listener_sees_idle(self, recorder):
        seen = []
        _, stop = photo_running(recorder)
        recorder.add_listener(lambda: seen.append(recorder.photo_recorded))
        stop.callback()

        assert seen == [True]

    def test_false_after_no_stats_timeout(self, recorder):
        timer = photo_in_progress(recorder)
        timer.callback()

        assert recorder.state == "idle"
        assert recorder.photo_recorded is False

    def test_false_when_start_write_fails(self, recorder, camera):
        _, start = photo_started(recorder)
        camera.set_error = RuntimeError("boom")
        start.callback()

        assert recorder.state == "idle"
        assert recorder.photo_recorded is False

    def test_new_photo_resets_flag(self, recorder):
        _, stop = photo_running(recorder)
        stop.callback()
        recorder.take_photo()

        assert recorder.state == "photo"
        assert recorder.photo_recorded is False

    def test_reset_flag_stays_false_after_no_stats(self, recorder):
        _, stop = photo_running(recorder)
        stop.callback()
        timer = photo_in_progress(recorder)
        timer.callback()

        assert recorder.photo_recorded is False

    def test_reset_flag_stays_false_after_failed_start(self, recorder, camera):
        _, stop = photo_running(recorder)
        stop.callback()
        _, start = photo_started(recorder)
        camera.set_error = RuntimeError("boom")
        start.callback()

        assert recorder.photo_recorded is False

    def test_ignored_take_photo_while_waiting_keeps_flag(self, recorder):
        photo_in_progress(recorder)
        recorder.take_photo()

        assert recorder.photo_recorded is False

    def test_ignored_take_photo_during_running_photo_keeps_flag(self, recorder):
        photo_running(recorder)
        recorder.take_photo()

        assert recorder.photo_recorded is True

    def test_ignored_take_photo_during_video_keeps_flag(self, recorder):
        _, stop = photo_running(recorder)
        stop.callback()
        recorder.start_video()
        recorder.take_photo()

        assert recorder.state == "video"
        assert recorder.photo_recorded is True

    def test_video_does_not_change_flag(self, recorder):
        recorder.start_video()
        recorder.stop_video()

        assert recorder.photo_recorded is False

    def test_stale_start_timer_does_not_set_flag(self, recorder):
        _, old_start = photo_started(recorder)
        FakeTimer.created[0].callback()
        recorder.take_photo()
        old_start.callback()

        assert recorder.photo_recorded is False


class TestListeners:
    def test_called_on_each_change(self, recorder):
        calls = []
        recorder.add_listener(lambda: calls.append(recorder.state))

        recorder.start_video()
        recorder.stop_video()
        recorder.take_photo()
        recorder.handle_stats(stats(60.0))
        FakeTimer.created[-1].callback()
        FakeTimer.created[-1].callback()

        assert calls == ["video", "idle", "photo", "idle"]

    def test_called_without_arguments(self, recorder):
        calls = []
        recorder.add_listener(lambda *args, **kwargs: calls.append((args, kwargs)))

        recorder.start_video()

        assert calls == [((), {})]

    def test_called_on_stop_timer_end(self, recorder):
        calls = []
        recorder.add_listener(lambda: calls.append(recorder.state))
        _, stop = photo_running(recorder)
        stop.callback()

        assert calls == ["photo", "idle"]

    def test_not_called_when_stats_arrive(self, recorder):
        calls = []
        photo_in_progress(recorder)
        recorder.add_listener(lambda: calls.append(1))
        recorder.handle_stats(stats(60.0))

        assert calls == []

    def test_not_called_when_start_timer_starts_recording(self, recorder):
        calls = []
        _, start = photo_started(recorder)
        recorder.add_listener(lambda: calls.append(1))
        start.callback()

        assert calls == []

    def test_not_called_when_nothing_changed(self, recorder):
        calls = []
        recorder.add_listener(lambda: calls.append(1))

        recorder.stop_video()
        recorder.handle_stats(stats(60.0))
        recorder.start_video()
        calls.clear()
        recorder.start_video()
        recorder.take_photo()

        assert calls == []

    def test_not_called_when_set_raises(self, recorder, camera):
        calls = []
        recorder.add_listener(lambda: calls.append(1))
        camera.set_error = RuntimeError("boom")

        recorder.start_video()

        assert calls == []

    def test_not_called_for_stale_timer(self, recorder):
        calls = []
        no_stats, _ = photo_running(recorder)
        recorder.add_listener(lambda: calls.append(1))
        no_stats.callback()

        assert calls == []

    def test_multiple_listeners_all_called(self, recorder):
        first, second = [], []
        recorder.add_listener(lambda: first.append(1))
        recorder.add_listener(lambda: second.append(1))

        recorder.start_video()

        assert first == [1]
        assert second == [1]

    def test_listener_exception_is_logged_and_others_run(self, recorder, caplog):
        calls = []

        def broken():
            raise RuntimeError("listener failed")

        recorder.add_listener(broken)
        recorder.add_listener(lambda: calls.append(recorder.state))

        with caplog.at_level(logging.ERROR):
            recorder.start_video()

        assert calls == ["video"]
        assert recorder.state == "video"
        assert caplog.records

    def test_listener_can_call_recorder_without_deadlock(self, recorder, camera):
        def stop_when_video():
            if recorder.state == "video":
                recorder.stop_video()

        recorder.add_listener(stop_when_video)

        worker = threading.Thread(target = recorder.start_video, daemon = True)
        worker.start()
        worker.join(JOIN_TIMEOUT)

        assert not worker.is_alive()
        assert recorder.state == "idle"
        assert camera.sets == [True, False]

    def test_listener_can_read_elapsed_without_deadlock(self, recorder):
        seen = []
        recorder.add_listener(lambda: seen.append(recorder.elapsed()))

        worker = threading.Thread(target = recorder.start_video, daemon = True)
        worker.start()
        worker.join(JOIN_TIMEOUT)

        assert not worker.is_alive()
        assert seen == [0.0]


class TestRace:
    def test_concurrent_stats_start_recording_once(self, recorder, camera):
        photo_in_progress(recorder)
        start = threading.Barrier(2)

        def fire_stats():
            start.wait()
            recorder.handle_stats(stats(60.0))

        threads = [threading.Thread(target = fire_stats) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(JOIN_TIMEOUT)

        assert recorder.state == "photo"
        assert camera.sets == []
        assert len(FakeTimer.created) == 2

        FakeTimer.created[-1].callback()

        assert camera.sets == [True]

    def test_stats_and_no_stats_timer_are_consistent(self, recorder, camera):
        no_stats = photo_in_progress(recorder)
        start = threading.Barrier(2)

        def fire_stats():
            start.wait()
            recorder.handle_stats(stats(60.0))

        def fire_timer():
            start.wait()
            no_stats.callback()

        threads = [threading.Thread(target = fire_stats), threading.Thread(target = fire_timer)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(JOIN_TIMEOUT)

        if recorder.state == "photo":
            assert camera.sets == []
        else:
            assert recorder.state == "idle"
            assert camera.sets in ([], [True, False])
