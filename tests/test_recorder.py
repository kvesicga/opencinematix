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


def stats(frame):
    return {"frameCount": frame}


def photo_in_progress(recorder, baseline = None):
    if baseline is not None:
        recorder.handle_stats(stats(baseline))
    recorder.take_photo()
    return FakeTimer.created[-1]


class TestConstants:
    def test_state_constants(self):
        assert recorder_module.IDLE == "idle"
        assert recorder_module.PHOTO == "photo"
        assert recorder_module.VIDEO == "video"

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

    def test_start_video_during_photo_is_ignored(self, recorder, camera):
        photo_in_progress(recorder)
        recorder.start_video()

        assert recorder.state == "photo"
        assert camera.sets == [True]

    def test_stop_video_during_photo_is_ignored(self, recorder, camera):
        photo_in_progress(recorder)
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
    def test_take_photo(self, recorder, camera):
        recorder.take_photo()

        assert recorder.state == "photo"
        assert camera.sets == [True]

    def test_timer_started_with_timeout(self, recorder):
        timer = photo_in_progress(recorder)

        assert len(FakeTimer.created) == 1
        assert timer.interval == 2.0
        assert timer.started

    def test_custom_timeout(self, camera, clock):
        recorder = Recorder(camera, clock = clock, timer = FakeTimer, photo_timeout = 0.75)
        recorder.take_photo()

        assert FakeTimer.created[0].interval == 0.75

    def test_elapsed_none_during_photo(self, recorder):
        recorder.take_photo()

        assert recorder.elapsed() is None

    def test_take_photo_during_photo_is_ignored(self, recorder, camera):
        photo_in_progress(recorder)
        recorder.take_photo()

        assert camera.sets == [True]
        assert len(FakeTimer.created) == 1

    def test_take_photo_during_video_is_ignored(self, recorder, camera):
        recorder.start_video()
        recorder.take_photo()

        assert recorder.state == "video"
        assert camera.sets == [True]
        assert FakeTimer.created == []

    def test_error_keeps_idle_and_starts_no_timer(self, recorder, camera, caplog):
        camera.set_error = RuntimeError("boom")

        with caplog.at_level(logging.ERROR):
            recorder.take_photo()

        assert recorder.state == "idle"
        assert FakeTimer.created == []
        assert any(r.exc_info for r in caplog.records)


class TestPhotoEndByStats:
    def test_no_baseline_frame_zero_keeps_photo(self, recorder, camera):
        photo_in_progress(recorder)
        recorder.handle_stats(stats(0))

        assert recorder.state == "photo"
        assert camera.sets == [True]

    def test_no_baseline_frame_one_ends(self, recorder, camera):
        timer = photo_in_progress(recorder)
        recorder.handle_stats(stats(1))

        assert recorder.state == "idle"
        assert camera.sets == [True, False]
        assert timer.cancelled

    def test_baseline_five_stale_five_keeps_photo_then_one_ends(self, recorder, camera):
        photo_in_progress(recorder, baseline = 5)
        recorder.handle_stats(stats(5))

        assert recorder.state == "photo"

        recorder.handle_stats(stats(1))

        assert recorder.state == "idle"
        assert camera.sets == [True, False]

    def test_baseline_one_stale_one_keeps_photo_then_two_ends(self, recorder, camera):
        photo_in_progress(recorder, baseline = 1)
        recorder.handle_stats(stats(1))

        assert recorder.state == "photo"

        recorder.handle_stats(stats(2))

        assert recorder.state == "idle"
        assert camera.sets == [True, False]

    def test_baseline_five_new_six_ends(self, recorder):
        photo_in_progress(recorder, baseline = 5)
        recorder.handle_stats(stats(6))

        assert recorder.state == "idle"

    def test_baseline_zero_zero_keeps_photo(self, recorder):
        photo_in_progress(recorder, baseline = 0)
        recorder.handle_stats(stats(0))

        assert recorder.state == "photo"

    def test_baseline_is_latest_value_before_photo(self, recorder):
        recorder.handle_stats(stats(3))
        recorder.handle_stats(stats(7))
        photo_in_progress(recorder)
        recorder.handle_stats(stats(7))

        assert recorder.state == "photo"

        recorder.handle_stats(stats(8))

        assert recorder.state == "idle"

    def test_stats_during_photo_do_not_change_baseline(self, recorder):
        photo_in_progress(recorder, baseline = 5)
        recorder.handle_stats(stats(0))
        recorder.handle_stats(stats(5))

        assert recorder.state == "photo"

    def test_second_photo_uses_new_baseline(self, recorder, camera):
        photo_in_progress(recorder, baseline = 2)
        recorder.handle_stats(stats(3))
        recorder.take_photo()
        recorder.handle_stats(stats(3))

        assert recorder.state == "photo"

        recorder.handle_stats(stats(4))

        assert recorder.state == "idle"
        assert camera.sets == [True, False, True, False]

    def test_stats_when_idle_do_nothing(self, recorder, camera):
        recorder.handle_stats(stats(4))

        assert recorder.state == "idle"
        assert camera.sets == []

    def test_stats_during_video_do_nothing(self, recorder, camera):
        recorder.start_video()
        recorder.handle_stats(stats(4))

        assert recorder.state == "video"
        assert camera.sets == [True]

    @pytest.mark.parametrize("data", [
        {},
        {"fps": 24.0},
        {"frameCount": None},
        {"frameCount": "3"},
        {"frameCount": 2.0},
    ])
    def test_missing_or_non_int_frame_count_is_ignored(self, recorder, camera, data):
        photo_in_progress(recorder)
        recorder.handle_stats(data)

        assert recorder.state == "photo"
        assert camera.sets == [True]

    def test_non_int_frame_count_does_not_change_baseline(self, recorder):
        recorder.handle_stats(stats(5))
        recorder.handle_stats({"frameCount": "9"})
        recorder.handle_stats({})
        photo_in_progress(recorder)
        recorder.handle_stats(stats(5))

        assert recorder.state == "photo"

    def test_stats_error_keeps_photo(self, recorder, camera, caplog):
        photo_in_progress(recorder)
        camera.set_error = RuntimeError("boom")

        with caplog.at_level(logging.ERROR):
            recorder.handle_stats(stats(1))

        assert recorder.state == "photo"
        assert any(r.exc_info for r in caplog.records)

    def test_stats_retry_after_error_ends_photo(self, recorder, camera):
        photo_in_progress(recorder)
        camera.set_error = RuntimeError("boom")
        recorder.handle_stats(stats(1))
        camera.set_error = None
        recorder.handle_stats(stats(2))

        assert recorder.state == "idle"
        assert camera.sets == [True, False]


class TestPhotoTimeout:
    def test_timeout_ends_photo_with_warning(self, recorder, camera, caplog):
        timer = photo_in_progress(recorder)

        with caplog.at_level(logging.WARNING):
            timer.callback()

        assert recorder.state == "idle"
        assert camera.sets == [True, False]
        assert any(r.levelno == logging.WARNING for r in caplog.records)

    def test_timeout_set_error_goes_to_video_and_logs(self, recorder, camera, caplog):
        timer = photo_in_progress(recorder)
        camera.set_error = RuntimeError("boom")

        with caplog.at_level(logging.DEBUG):
            timer.callback()

        assert recorder.state == "video"
        assert any(r.levelno >= logging.ERROR and r.exc_info for r in caplog.records)

    def test_timeout_set_error_notifies_listeners(self, recorder, camera):
        calls = []
        timer = photo_in_progress(recorder)
        recorder.add_listener(lambda: calls.append(recorder.state))
        camera.set_error = RuntimeError("boom")

        timer.callback()

        assert calls == ["video"]

    def test_timeout_set_error_elapsed_counts_from_timeout(self, recorder, camera, clock):
        timer = photo_in_progress(recorder)
        clock.now += 2.0
        camera.set_error = RuntimeError("boom")
        timer.callback()
        clock.now += 3.5

        assert recorder.elapsed() == pytest.approx(3.5)

    def test_stop_video_after_failed_timeout_goes_idle(self, recorder, camera):
        timer = photo_in_progress(recorder)
        camera.set_error = RuntimeError("boom")
        timer.callback()
        camera.set_error = None
        recorder.stop_video()

        assert recorder.state == "idle"
        assert camera.sets == [True, False]
        assert recorder.elapsed() is None

    def test_failed_timeout_stays_video_when_stop_fails_again(self, recorder, camera):
        timer = photo_in_progress(recorder)
        camera.set_error = RuntimeError("boom")
        timer.callback()
        recorder.stop_video()

        assert recorder.state == "video"

    def test_timeout_success_stays_idle(self, recorder, camera):
        timer = photo_in_progress(recorder)
        timer.callback()

        assert recorder.state == "idle"
        assert recorder.elapsed() is None

    def test_timer_after_stats_end_does_nothing(self, recorder, camera):
        timer = photo_in_progress(recorder)
        recorder.handle_stats(stats(1))
        timer.callback()

        assert camera.sets == [True, False]
        assert recorder.state == "idle"

    def test_stale_timer_does_not_end_new_photo(self, recorder, camera):
        old = photo_in_progress(recorder)
        recorder.handle_stats(stats(1))
        recorder.take_photo()
        old.callback()

        assert recorder.state == "photo"
        assert camera.sets == [True, False, True]

    def test_stale_timer_after_timeout_end_and_new_photo(self, recorder, camera):
        old = photo_in_progress(recorder)
        old.callback()
        recorder.take_photo()
        old.callback()

        assert recorder.state == "photo"
        assert camera.sets == [True, False, True]

    def test_timer_after_video_started_does_nothing(self, recorder, camera):
        old = photo_in_progress(recorder)
        recorder.handle_stats(stats(1))
        recorder.start_video()
        old.callback()

        assert recorder.state == "video"
        assert camera.sets == [True, False, True]

    def test_timer_fires_twice_stops_once(self, recorder, camera):
        timer = photo_in_progress(recorder)
        timer.callback()
        timer.callback()

        assert camera.sets == [True, False]

    def test_real_timer_ends_photo(self, camera, clock):
        recorder = Recorder(camera, clock = clock, photo_timeout = 0.05)
        done = threading.Event()
        recorder.add_listener(lambda: done.set() if recorder.state == "idle" else None)
        recorder.take_photo()

        assert done.wait(JOIN_TIMEOUT)
        assert camera.sets == [True, False]


class TestListeners:
    def test_called_on_each_change(self, recorder):
        calls = []
        recorder.add_listener(lambda: calls.append(recorder.state))

        recorder.start_video()
        recorder.stop_video()
        recorder.take_photo()
        recorder.handle_stats(stats(1))

        assert calls == ["video", "idle", "photo", "idle"]

    def test_called_without_arguments(self, recorder):
        calls = []
        recorder.add_listener(lambda *args, **kwargs: calls.append((args, kwargs)))

        recorder.start_video()

        assert calls == [((), {})]

    def test_called_on_timeout_end(self, recorder):
        calls = []
        recorder.add_listener(lambda: calls.append(recorder.state))
        timer = photo_in_progress(recorder)
        timer.callback()

        assert calls == ["photo", "idle"]

    def test_not_called_when_nothing_changed(self, recorder):
        calls = []
        recorder.add_listener(lambda: calls.append(1))

        recorder.stop_video()
        recorder.handle_stats(stats(3))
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
        recorder.take_photo()

        assert calls == []

    def test_not_called_for_stale_timer(self, recorder):
        calls = []
        timer = photo_in_progress(recorder)
        recorder.handle_stats(stats(1))
        recorder.add_listener(lambda: calls.append(1))
        timer.callback()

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
    def test_stats_and_timer_stop_only_once(self, recorder, camera):
        timer = photo_in_progress(recorder)
        start = threading.Barrier(2)

        def fire_stats():
            start.wait()
            recorder.handle_stats(stats(1))

        def fire_timer():
            start.wait()
            timer.callback()

        threads = [threading.Thread(target = fire_stats), threading.Thread(target = fire_timer)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(JOIN_TIMEOUT)

        assert recorder.state == "idle"
        assert camera.sets == [True, False]
