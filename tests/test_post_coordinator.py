import logging
import threading
from types import SimpleNamespace

import pytest

from control.recorder import IDLE, PHOTO, VIDEO
from post.coordinator import Coordinator
from post.queue import Job


class FakeRecorder:
    def __init__(self, state = IDLE):
        self.state = state
        self.photo_recorded = False
        self.listeners = []

    def add_listener(self, callback):
        self.listeners.append(callback)

    def change(self, state):
        self.state = state
        for listener in list(self.listeners):
            listener()


class FakeQueue:
    def __init__(self):
        self.calls = []

    def submit(self, job):
        self.calls.append(("submit", job))

    def pause(self):
        self.calls.append(("pause",))

    def resume(self):
        self.calls.append(("resume",))


class FakeCamera:
    def __init__(self, preset = "off", error = None, noise_filter = "off", noise_error = None):
        self.preset = preset
        self.error = error
        self.noise_filter = noise_filter
        self.noise_error = noise_error
        self.requests = []

    def get(self, parameter):
        self.requests.append(parameter)
        if self.error:
            raise self.error
        if parameter == "noise_filter":
            if self.noise_error:
                raise self.noise_error
            return self.noise_filter
        return self.preset


class FakeClock:
    def __init__(self, now = 100.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def recorder():
    return FakeRecorder()


@pytest.fixture
def queue():
    return FakeQueue()


@pytest.fixture
def camera():
    return FakeCamera()


@pytest.fixture
def registry():
    return SimpleNamespace(
        presets = {
            "off": {"label": "Off", "style": None},
            "warm": {"label": "Warm", "style": "warm-style"},
            "mono": {"label": "Mono", "style": "mono-style"},
        },
        parameters = {
            "preset": {"default": "off"},
            "noise_filter": {"default": "off", "values": ["off", "on"]},
            "noise": {"default": "off", "values": ["off", "fast", "high"]},
        },
    )


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def coordinator(recorder, queue, camera, registry, clock):
    return Coordinator(recorder, queue, camera, registry, clock)


def shoot(recorder, clock, start = 100.0, end = 101.5, recorded = True):
    clock.now = start
    recorder.change(PHOTO)
    recorder.photo_recorded = recorded
    clock.now = end
    recorder.change(IDLE)


def test_registers_one_listener(coordinator, recorder):
    assert len(recorder.listeners) == 1
    assert callable(recorder.listeners[0])


def test_idle_at_construction_does_nothing(coordinator, queue):
    assert queue.calls == []


def test_video_at_construction_pauses_queue(recorder, queue, camera, registry, clock):
    recorder.state = VIDEO
    Coordinator(recorder, queue, camera, registry, clock)

    assert queue.calls == [("pause",)]


def test_photo_at_construction_does_not_pause(recorder, queue, camera, registry, clock):
    recorder.state = PHOTO
    Coordinator(recorder, queue, camera, registry, clock)

    assert queue.calls == []


def test_job_style_comes_from_preset(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    shoot(recorder, clock, 100.0, 101.5)

    assert queue.calls == [("submit", Job(100.0, 101.5, "warm-style", "off"))]


def test_off_preset_submits_job_without_style(coordinator, recorder, queue, camera, clock):
    camera.preset = "off"
    shoot(recorder, clock, 10.0, 12.0)

    assert queue.calls == [("submit", Job(10.0, 12.0, None, "off"))]


def test_preset_is_read_from_preset_parameter(coordinator, recorder, camera, clock):
    shoot(recorder, clock)

    assert camera.requests == ["preset", "noise_filter"]


def test_preset_is_read_when_photo_begins(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    clock.now = 100.0
    recorder.change(PHOTO)
    camera.preset = "mono"
    clock.now = 102.0
    recorder.photo_recorded = True
    recorder.change(IDLE)

    assert queue.calls == [("submit", Job(100.0, 102.0, "warm-style", "off"))]


def test_preset_change_to_off_during_photo_does_not_matter(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    recorder.change(PHOTO)
    camera.preset = "off"
    recorder.photo_recorded = True
    recorder.change(IDLE)

    assert [call[0] for call in queue.calls] == ["submit"]


def test_preset_off_at_start_but_changed_later_submits_job_without_style(
    coordinator, recorder, queue, camera, clock
):
    camera.preset = "off"
    clock.now = 5.0
    recorder.change(PHOTO)
    camera.preset = "warm"
    clock.now = 6.0
    recorder.photo_recorded = True
    recorder.change(IDLE)

    assert queue.calls == [("submit", Job(5.0, 6.0, None, "off"))]


def test_preset_is_read_once_per_photo(coordinator, recorder, camera, clock):
    shoot(recorder, clock)
    shoot(recorder, clock)

    assert camera.requests == ["preset", "noise_filter", "preset", "noise_filter"]


def test_camera_error_at_end_only_does_not_matter(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    recorder.change(PHOTO)
    camera.error = RuntimeError("redis down")
    recorder.photo_recorded = True
    recorder.change(IDLE)

    assert [call[0] for call in queue.calls] == ["submit"]


def test_camera_error_at_start_gives_no_job_even_if_fixed_later(
    coordinator, recorder, queue, camera, clock
):
    camera.error = RuntimeError("redis down")
    recorder.change(PHOTO)
    camera.error = None
    camera.preset = "warm"
    recorder.photo_recorded = True
    recorder.change(IDLE)

    assert queue.calls == []


def test_failed_preset_read_does_not_reuse_earlier_preset(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    shoot(recorder, clock, 1.0, 2.0)
    queue.calls.clear()
    camera.error = RuntimeError("redis down")
    shoot(recorder, clock, 3.0, 4.0)

    assert queue.calls == []


def test_photo_not_recorded_submits_nothing(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    shoot(recorder, clock, recorded = False)

    assert queue.calls == []


def test_photo_recorded_is_read_when_photo_ends(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    recorder.photo_recorded = True
    recorder.change(PHOTO)
    recorder.photo_recorded = False
    recorder.change(IDLE)

    assert queue.calls == []


def test_unrecorded_photo_does_not_stop_later_photos(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    shoot(recorder, clock, 1.0, 2.0, recorded = False)
    shoot(recorder, clock, 3.0, 4.0)

    assert queue.calls == [("submit", Job(3.0, 4.0, "warm-style", "off"))]


def test_recorded_photo_turning_into_video_submits_nothing(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    recorder.change(PHOTO)
    recorder.photo_recorded = True
    recorder.change(VIDEO)
    recorder.change(IDLE)

    assert queue.calls == [("pause",), ("resume",)]


def test_start_time_is_taken_when_photo_begins(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    clock.now = 50.0
    recorder.change(PHOTO)
    clock.now = 75.0
    recorder.photo_recorded = True
    recorder.change(IDLE)

    assert queue.calls[0][1].start == 50.0
    assert queue.calls[0][1].end == 75.0


def test_each_photo_gets_its_own_times(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    shoot(recorder, clock, 10.0, 11.0)
    shoot(recorder, clock, 20.0, 21.0)

    assert queue.calls == [
        ("submit", Job(10.0, 11.0, "warm-style", "off")),
        ("submit", Job(20.0, 21.0, "warm-style", "off")),
    ]


def test_preset_off_submits_job_without_style(coordinator, recorder, queue, camera, clock):
    camera.preset = "off"
    shoot(recorder, clock, 1.0, 2.0)

    assert queue.calls == [("submit", Job(1.0, 2.0, None, "off"))]


def test_preset_none_uses_default_style(coordinator, recorder, queue, camera, registry, clock):
    registry.parameters["preset"]["default"] = "warm"
    camera.preset = None
    shoot(recorder, clock, 1.0, 2.0)

    assert queue.calls == [("submit", Job(1.0, 2.0, "warm-style", "off"))]


def test_unknown_preset_uses_default_style(coordinator, recorder, queue, camera, registry, clock):
    registry.parameters["preset"]["default"] = "mono"
    camera.preset = "sepia"
    shoot(recorder, clock, 1.0, 2.0)

    assert queue.calls == [("submit", Job(1.0, 2.0, "mono-style", "off"))]


def test_preset_none_with_off_default_submits_job_without_style(coordinator, recorder, queue, camera, clock):
    camera.preset = None
    shoot(recorder, clock, 1.0, 2.0)

    assert queue.calls == [("submit", Job(1.0, 2.0, None, "off"))]


def test_unknown_preset_with_off_default_submits_job_without_style(coordinator, recorder, queue, camera, clock):
    camera.preset = "sepia"
    shoot(recorder, clock, 1.0, 2.0)

    assert queue.calls == [("submit", Job(1.0, 2.0, None, "off"))]


def test_empty_preset_uses_default_style(coordinator, recorder, queue, camera, registry, clock):
    registry.parameters["preset"]["default"] = "warm"
    camera.preset = ""
    shoot(recorder, clock, 1.0, 2.0)

    assert queue.calls == [("submit", Job(1.0, 2.0, "warm-style", "off"))]


def test_off_preset_does_not_stop_later_photos(coordinator, recorder, queue, camera, clock):
    camera.preset = "off"
    shoot(recorder, clock, 1.0, 2.0)
    camera.preset = "mono"
    shoot(recorder, clock, 3.0, 4.0)

    assert queue.calls == [
        ("submit", Job(1.0, 2.0, None, "off")),
        ("submit", Job(3.0, 4.0, "mono-style", "off")),
    ]


def test_unrecorded_photo_with_unknown_preset_submits_nothing(
    coordinator, recorder, queue, camera, clock
):
    camera.preset = "sepia"
    shoot(recorder, clock, recorded = False)

    assert queue.calls == []


def test_camera_error_submits_nothing_and_logs(
    coordinator, recorder, queue, camera, clock, caplog
):
    camera.error = RuntimeError("redis down")

    with caplog.at_level(logging.WARNING):
        shoot(recorder, clock)

    assert queue.calls == []
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_camera_error_does_not_raise_from_listener(coordinator, recorder, camera, clock):
    camera.error = RuntimeError("redis down")
    shoot(recorder, clock)


def test_recovers_after_camera_error(coordinator, recorder, queue, camera, clock):
    camera.error = RuntimeError("redis down")
    shoot(recorder, clock, 1.0, 2.0)
    camera.error = None
    camera.preset = "warm"
    shoot(recorder, clock, 3.0, 4.0)

    assert queue.calls == [("submit", Job(3.0, 4.0, "warm-style", "off"))]


def test_failed_photo_stop_submits_nothing_and_pauses(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    recorder.change(PHOTO)
    recorder.change(VIDEO)

    assert queue.calls == [("pause",)]


def test_video_after_failed_photo_stop_resumes_on_idle(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    recorder.change(PHOTO)
    recorder.change(VIDEO)
    recorder.change(IDLE)

    assert queue.calls == [("pause",), ("resume",)]


def test_idle_to_video_pauses(coordinator, recorder, queue):
    recorder.change(VIDEO)

    assert queue.calls == [("pause",)]


def test_video_to_idle_resumes(coordinator, recorder, queue):
    recorder.change(VIDEO)
    recorder.change(IDLE)

    assert queue.calls == [("pause",), ("resume",)]


def test_video_to_idle_submits_nothing(coordinator, recorder, queue, camera):
    camera.preset = "warm"
    recorder.change(VIDEO)
    recorder.change(IDLE)

    assert [call[0] for call in queue.calls] == ["pause", "resume"]


def test_video_at_construction_then_idle_resumes(
    recorder, queue, camera, registry, clock
):
    recorder.state = VIDEO
    Coordinator(recorder, queue, camera, registry, clock)
    recorder.change(IDLE)

    assert queue.calls == [("pause",), ("resume",)]


def test_idle_to_photo_does_not_touch_queue(coordinator, recorder, queue):
    recorder.change(PHOTO)

    assert queue.calls == []


def test_photo_reads_preset_when_it_begins(coordinator, recorder, camera):
    recorder.change(PHOTO)

    assert camera.requests == ["preset", "noise_filter"]


def test_photo_end_does_not_read_preset(coordinator, recorder, camera):
    recorder.change(PHOTO)
    camera.requests.clear()
    recorder.photo_recorded = True
    recorder.change(IDLE)

    assert camera.requests == []


@pytest.mark.parametrize("state", [IDLE, PHOTO, VIDEO])
def test_repeated_state_does_nothing(coordinator, recorder, queue, camera, state):
    if state != IDLE:
        recorder.change(state)
    queue.calls.clear()
    camera.requests.clear()

    recorder.change(state)
    recorder.change(state)

    assert queue.calls == []
    assert camera.requests == []


def test_repeated_idle_after_photo_submits_once(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    shoot(recorder, clock, 1.0, 2.0)
    recorder.change(IDLE)

    assert queue.calls == [("submit", Job(1.0, 2.0, "warm-style", "off"))]


def test_repeated_photo_keeps_first_start_time(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    clock.now = 1.0
    recorder.change(PHOTO)
    clock.now = 2.0
    recorder.change(PHOTO)
    clock.now = 3.0
    recorder.photo_recorded = True
    recorder.change(IDLE)

    assert queue.calls == [("submit", Job(1.0, 3.0, "warm-style", "off"))]


def test_pause_resume_cycle_repeats(coordinator, recorder, queue):
    recorder.change(VIDEO)
    recorder.change(IDLE)
    recorder.change(VIDEO)
    recorder.change(IDLE)

    assert queue.calls == [("pause",), ("resume",), ("pause",), ("resume",)]


class BlockingCamera(FakeCamera):
    def __init__(self):
        super().__init__("warm")
        self.entered = threading.Event()
        self.release = threading.Event()

    def get(self, parameter):
        self.entered.set()
        assert self.release.wait(5.0)
        return super().get(parameter)


def test_listener_calls_are_serialised(recorder, queue, registry, clock):
    camera = BlockingCamera()
    Coordinator(recorder, queue, camera, registry, clock)
    recorder.state = PHOTO
    listener = recorder.listeners[0]
    first = threading.Thread(target = listener)
    second = threading.Thread(target = listener)

    first.start()
    assert camera.entered.wait(2.0)
    second.start()
    second.join(0.2)
    blocked = second.is_alive()
    camera.release.set()
    first.join(5.0)
    second.join(5.0)

    assert blocked


def test_concurrent_listener_calls_submit_once_per_photo(
    coordinator, recorder, queue, camera, clock
):
    camera.preset = "warm"
    listener = recorder.listeners[0]
    iterations = 200

    def both():
        barrier = threading.Barrier(2)

        def call():
            barrier.wait()
            listener()

        threads = [threading.Thread(target = call) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5.0)

    for _ in range(iterations):
        recorder.state = PHOTO
        both()
        recorder.state = IDLE
        recorder.photo_recorded = True
        both()

    submits = [call for call in queue.calls if call[0] == "submit"]
    assert len(submits) == iterations
    assert len(queue.calls) == iterations


@pytest.mark.parametrize("value, expected", [("off", False), ("on", True)])
def test_job_carries_noise_filter_read_at_photo_start(coordinator, recorder, queue, camera, clock, value, expected):
    camera.noise_filter = value
    shoot(recorder, clock, 1.0, 2.0)

    assert queue.calls == [("submit", Job(1.0, 2.0, None, expected))]


def test_noise_filter_is_read_right_after_preset(coordinator, recorder, camera):
    recorder.change(PHOTO)

    assert camera.requests == ["preset", "noise_filter"]


def test_noise_filter_is_read_when_photo_begins(coordinator, recorder, queue, camera, clock):
    camera.noise_filter = "on"
    recorder.change(PHOTO)
    camera.noise_filter = "off"
    recorder.photo_recorded = True
    recorder.change(IDLE)

    assert queue.calls[0][1].noise_filter is True


def test_noise_filter_end_does_not_read_again(coordinator, recorder, camera):
    recorder.change(PHOTO)
    camera.requests.clear()
    recorder.photo_recorded = True
    recorder.change(IDLE)

    assert camera.requests == []


def test_noise_filter_combines_with_preset_style(coordinator, recorder, queue, camera, clock):
    camera.preset = "warm"
    camera.noise_filter = "on"
    shoot(recorder, clock, 1.0, 2.0)

    assert queue.calls == [("submit", Job(1.0, 2.0, "warm-style", True))]


@pytest.mark.parametrize("noise", [None, "", "OFF", "ON", "fast", "high", "medium", 1, True])
def test_unknown_noise_filter_counts_as_off(coordinator, recorder, queue, camera, clock, noise):
    camera.noise_filter = noise
    shoot(recorder, clock, 1.0, 2.0)

    assert queue.calls == [("submit", Job(1.0, 2.0, None, False))]


def test_noise_filter_read_error_counts_as_off_and_logs(coordinator, recorder, queue, camera, clock, caplog):
    camera.preset = "warm"
    camera.noise_error = RuntimeError("redis down")

    with caplog.at_level(logging.WARNING):
        shoot(recorder, clock, 1.0, 2.0)

    assert queue.calls == [("submit", Job(1.0, 2.0, "warm-style", False))]
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_noise_filter_error_does_not_leak_into_next_photo(coordinator, recorder, queue, camera, clock):
    camera.noise_error = RuntimeError("redis down")
    shoot(recorder, clock, 1.0, 2.0)
    camera.noise_error = None
    camera.noise_filter = "on"
    shoot(recorder, clock, 3.0, 4.0)

    assert queue.calls[1] == ("submit", Job(3.0, 4.0, None, True))


def test_noise_filter_does_not_carry_over_to_next_photo(coordinator, recorder, queue, camera, clock):
    camera.noise_filter = "on"
    shoot(recorder, clock, 1.0, 2.0)
    camera.noise_filter = "off"
    shoot(recorder, clock, 3.0, 4.0)

    assert [call[1].noise_filter for call in queue.calls] == [True, False]


def test_video_start_clears_noise_filter(coordinator, recorder, queue, camera, clock):
    camera.noise_filter = "on"
    recorder.change(PHOTO)
    recorder.photo_recorded = True
    recorder.change(VIDEO)
    recorder.change(IDLE)

    assert queue.calls == [("pause",), ("resume",)]


def test_failed_preset_read_submits_nothing_even_with_noise_filter(coordinator, recorder, queue, camera, clock):
    camera.error = RuntimeError("redis down")
    camera.noise_filter = "on"
    shoot(recorder, clock)

    assert queue.calls == []
