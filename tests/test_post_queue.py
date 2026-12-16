import logging
import signal
import threading
import time
from pathlib import Path

import pytest

from post.queue import DevelopQueue, Job

WAIT = 2.0


def wait_for(predicate, timeout = WAIT):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)

    return predicate()


class FakeProcess:
    def __init__(self, pid, returncode = None):
        self.pid = pid
        self.returncode = returncode


class FakeFinder:
    def __init__(self, missing = (), failing = ()):
        self.calls = []
        self.missing = set(missing)
        self.failing = set(failing)

    def find(self, start, end):
        self.calls.append((start, end))
        if start in self.failing:
            raise RuntimeError("find failed")
        if start in self.missing:
            return None

        return Path(f"/media/{start}.dng")


class FakeDeveloper:
    def __init__(self, hold = False, failing = (), setup_failing = ()):
        self.release = threading.Event()
        if not hold:
            self.release.set()
        self.failing = set(failing)
        self.setup_failing = set(setup_failing)
        self.lock = threading.Lock()
        self.setups = []
        self.started = []
        self.finished = []
        self.configdirs = {}
        self.styles = {}
        self.noises = {}
        self.processes = {}
        self.running = 0
        self.peak = 0

    def setup(self, worker):
        with self.lock:
            self.setups.append(worker)
        if worker in self.setup_failing:
            raise RuntimeError("setup failed")

        return f"/conf/w{worker}"

    def develop(self, dng, style, noise_filter, configdir, on_start = None):
        number = float(Path(dng).stem)
        name = int(number) if number.is_integer() else number
        process = FakeProcess(1000 + len(self.started))
        with self.lock:
            self.started.append(name)
            self.styles[name] = style
            self.noises[name] = noise_filter
            self.configdirs[name] = configdir
            self.processes[name] = process
            self.running += 1
            self.peak = max(self.peak, self.running)
        try:
            if on_start:
                on_start(process)
            if not self.release.wait(WAIT * 2):
                raise TimeoutError("develop never released")
            if name in self.failing:
                raise RuntimeError("develop failed")

            return Path(f"/media/JPEG/{name}.jpg")
        finally:
            with self.lock:
                self.running -= 1
                self.finished.append(name)


class FakeKill:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, pid, sig):
        with self.lock:
            self.calls.append((pid, sig))

    def sent(self, sig):
        with self.lock:
            return [pid for pid, s in self.calls if s == sig]

    def count(self):
        with self.lock:
            return len(self.calls)


def job(name, style = None, noise_filter = False):
    return Job(name, name + 0.5 if isinstance(name, (int, float)) else name, style, noise_filter)


@pytest.fixture
def kill():
    return FakeKill()


@pytest.fixture
def made():
    queues = []
    developers = []
    yield queues, developers
    for developer in developers:
        developer.release.set()
    for queue in queues:
        queue.close(timeout = 1.0)


@pytest.fixture
def build(made, kill):
    queues, developers = made

    def factory(finder = None, developer = None, workers = 1, started = True):
        finder = finder or FakeFinder()
        developer = developer or FakeDeveloper()
        queue = DevelopQueue(finder, developer, workers = workers, kill = kill)
        queues.append(queue)
        developers.append(developer)
        if started:
            queue.start()

        return queue, finder, developer

    return factory


def test_job_fields():
    j = Job(1.0, 2.0, "style", False)

    assert (j.start, j.end, j.style, j.noise_filter) == (1.0, 2.0, "style", False)
    assert Job._fields == ("start", "end", "style", "noise_filter")
    assert Job(1.0, 2.0, None, False).style is None


def test_submit_returns_immediately_while_develop_blocked(build):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])

    begin = time.monotonic()
    queue.submit(job(2))
    queue.submit(job(3))

    assert time.monotonic() - begin < 0.5
    assert developer.started == [1]
    assert queue.pending() == 3


def test_submit_before_start_is_developed_after_start(build):
    queue, finder, developer = build(started = False)
    queue.submit(job(1))

    assert queue.pending() == 1
    assert developer.started == []

    queue.start()

    assert wait_for(lambda: developer.finished == [1])


def test_fifo_order_with_one_worker(build):
    queue, finder, developer = build()
    for n in range(1, 6):
        queue.submit(job(n))

    assert wait_for(lambda: developer.finished == [1, 2, 3, 4, 5])
    assert finder.calls == [(n, n + 0.5) for n in range(1, 6)]


def test_finder_receives_start_and_end(build):
    queue, finder, developer = build()
    queue.submit(Job(10.0, 12.5, None, False))

    assert wait_for(lambda: developer.finished == [10.0])
    assert finder.calls == [(10.0, 12.5)]


def test_style_passed_through_to_develop(build):
    queue, finder, developer = build()
    queue.submit(Job(1, 1.5, "t3mujinpack - Colour|Portra 400", False))
    queue.submit(Job(2, 2.5, None, False))

    assert wait_for(lambda: len(developer.finished) == 2)
    assert developer.styles[1] == "t3mujinpack - Colour|Portra 400"
    assert developer.styles[2] is None


def test_noise_passed_through_to_develop(build):
    queue, finder, developer = build()
    queue.submit(Job(1, 1.5, None, True))
    queue.submit(Job(2, 2.5, "style", True))
    queue.submit(Job(3, 3.5, None, False))

    assert wait_for(lambda: len(developer.finished) == 3)
    assert developer.noises == {1: True, 2: True, 3: False}


def test_develop_gets_dng_from_finder_and_worker_configdir(build):
    queue, finder, developer = build()
    queue.submit(job(7))

    assert wait_for(lambda: developer.finished == [7])
    assert developer.configdirs[7] == "/conf/w0"


def test_two_workers_develop_concurrently(build):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True), workers = 2)
    queue.submit(job(1))
    queue.submit(job(2))

    assert wait_for(lambda: sorted(developer.started) == [1, 2])
    assert developer.peak == 2
    assert queue.pending() == 2

    developer.release.set()

    assert wait_for(lambda: queue.pending() == 0)


def test_one_worker_never_develops_two_at_once(build):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True), workers = 1)
    queue.submit(job(1))
    queue.submit(job(2))
    assert wait_for(lambda: developer.started == [1])

    assert developer.peak == 1
    developer.release.set()

    assert wait_for(lambda: developer.finished == [1, 2])
    assert developer.peak == 1


def test_pending_counts_waiting_and_running(build):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    assert queue.pending() == 0

    queue.submit(job(1))
    queue.submit(job(2))
    assert wait_for(lambda: developer.started == [1])

    assert queue.pending() == 2

    developer.release.set()

    assert wait_for(lambda: queue.pending() == 0)


def test_pending_counts_running_job_until_develop_returns(build):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])

    assert queue.pending() == 1


def test_listener_called_on_every_change(build):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    seen = []
    queue.add_listener(lambda: seen.append(queue.pending()))

    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])
    queue.submit(job(2))
    developer.release.set()

    assert wait_for(lambda: queue.pending() == 0 and seen and seen[-1] == 0)
    assert seen[0] == 1
    assert 2 in seen
    assert seen.count(0) == 1
    assert seen[-1] == 0


def test_listener_called_when_job_is_skipped(build):
    queue, finder, developer = build(finder = FakeFinder(missing = [1]))
    seen = []
    queue.add_listener(lambda: seen.append(queue.pending()))

    queue.submit(job(1))

    assert wait_for(lambda: seen[-1:] == [0])
    assert seen[0] == 1


def test_listener_called_outside_lock(build):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    probed = threading.Event()
    results = []

    def listener():
        if probed.is_set():
            return
        probed.set()
        done = threading.Event()

        def probe():
            queue.pending()
            queue.submit(job(99))
            done.set()

        threading.Thread(target = probe, daemon = True).start()
        results.append(done.wait(WAIT))

    queue.add_listener(listener)
    queue.submit(job(1))

    assert wait_for(lambda: results)
    assert results[0] is True


def test_listener_exception_is_logged_and_ignored(build, caplog):
    queue, finder, developer = build()
    calls = []

    def bad():
        calls.append(1)
        raise RuntimeError("listener broke")

    seen = []
    queue.add_listener(bad)
    queue.add_listener(lambda: seen.append(queue.pending()))

    with caplog.at_level(logging.ERROR):
        queue.submit(job(1))
        assert wait_for(lambda: seen[-1:] == [0])

    assert calls
    assert "listener broke" in caplog.text or any(r.exc_info for r in caplog.records)
    assert developer.finished == [1]


def test_finder_none_skips_develop_and_decrements_pending(build):
    queue, finder, developer = build(finder = FakeFinder(missing = [1]))
    queue.submit(job(1))

    assert wait_for(lambda: queue.pending() == 0)
    assert finder.calls == [(1, 1.5)]
    assert developer.started == []


def test_finder_none_does_not_stop_next_job(build):
    queue, finder, developer = build(finder = FakeFinder(missing = [1]))
    queue.submit(job(1))
    queue.submit(job(2))

    assert wait_for(lambda: developer.finished == [2])
    assert queue.pending() == 0


def test_finder_exception_logged_and_worker_continues(build, caplog):
    queue, finder, developer = build(finder = FakeFinder(failing = [1]))

    with caplog.at_level(logging.ERROR):
        queue.submit(job(1))
        queue.submit(job(2))
        assert wait_for(lambda: developer.finished == [2])

    assert wait_for(lambda: queue.pending() == 0)
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_develop_exception_logged_and_worker_continues(build, caplog):
    queue, finder, developer = build(developer = FakeDeveloper(failing = [1]))

    with caplog.at_level(logging.ERROR):
        queue.submit(job(1))
        queue.submit(job(2))
        assert wait_for(lambda: developer.finished == [1, 2])

    assert wait_for(lambda: queue.pending() == 0)
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_setup_called_once_per_worker_with_index(build):
    queue, finder, developer = build(workers = 3)

    assert wait_for(lambda: sorted(developer.setups) == [0, 1, 2])
    queue.submit(job(1))
    queue.submit(job(2))
    assert wait_for(lambda: queue.pending() == 0)
    assert sorted(developer.setups) == [0, 1, 2]


def test_each_worker_uses_its_own_configdir(build):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True), workers = 2)
    queue.submit(job(1))
    queue.submit(job(2))

    assert wait_for(lambda: sorted(developer.started) == [1, 2])
    assert sorted(developer.configdirs.values()) == ["/conf/w0", "/conf/w1"]


def test_setup_failure_leaves_other_worker_working(build, caplog):
    developer = FakeDeveloper(setup_failing = [0])

    with caplog.at_level(logging.ERROR):
        queue, finder, developer = build(developer = developer, workers = 2)
        queue.submit(job(1))
        queue.submit(job(2))
        queue.submit(job(3))
        assert wait_for(lambda: sorted(developer.finished) == [1, 2, 3])

    assert set(developer.configdirs.values()) == {"/conf/w1"}
    assert any(r.levelno >= logging.ERROR for r in caplog.records)
    assert wait_for(lambda: queue.pending() == 0)


def test_pause_stops_new_jobs_from_starting(build, kill):
    queue, finder, developer = build()
    queue.pause()
    queue.submit(job(1))
    queue.submit(job(2))

    assert not wait_for(lambda: developer.started, timeout = 0.3)
    assert queue.pending() == 2
    assert finder.calls == []


def test_pause_sigstops_running_process(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])

    queue.pause()

    assert kill.calls == [(developer.processes[1].pid, signal.SIGSTOP)]


def test_pause_sigstops_every_running_process(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True), workers = 2)
    queue.submit(job(1))
    queue.submit(job(2))
    assert wait_for(lambda: sorted(developer.started) == [1, 2])

    queue.pause()

    expected = {developer.processes[1].pid, developer.processes[2].pid}
    assert set(kill.sent(signal.SIGSTOP)) == expected
    assert kill.count() == 2


def test_pause_does_not_start_queued_job_after_running_finishes(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    queue.submit(job(2))
    assert wait_for(lambda: developer.started == [1])

    queue.pause()
    developer.release.set()

    assert wait_for(lambda: developer.finished == [1])
    assert not wait_for(lambda: 2 in developer.started, timeout = 0.3)
    assert queue.pending() == 1


def test_resume_sigconts_and_continues_jobs(build, kill):
    queue, finder, developer = build()
    queue.pause()
    queue.submit(job(1))
    queue.submit(job(2))
    assert not wait_for(lambda: developer.started, timeout = 0.2)

    queue.resume()

    assert wait_for(lambda: developer.finished == [1, 2])
    assert wait_for(lambda: queue.pending() == 0)


def test_resume_sends_sigcont_to_running_process(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])
    pid = developer.processes[1].pid

    queue.pause()
    queue.resume()

    assert kill.calls == [(pid, signal.SIGSTOP), (pid, signal.SIGCONT)]


def test_pause_is_idempotent(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])

    queue.pause()
    queue.pause()

    assert kill.sent(signal.SIGSTOP) == [developer.processes[1].pid]
    assert kill.count() == 1


def test_resume_without_pause_sends_nothing(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])

    queue.resume()

    assert kill.count() == 0


def test_second_resume_sends_nothing(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])

    queue.pause()
    queue.resume()
    queue.resume()

    assert kill.count() == 2


def test_pause_resume_cycle_works_twice(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])
    pid = developer.processes[1].pid

    queue.pause()
    queue.resume()
    queue.pause()
    queue.resume()

    assert kill.calls == [(pid, signal.SIGSTOP), (pid, signal.SIGCONT)] * 2


def test_process_started_while_paused_gets_sigstop_right_away(build, kill):
    entered = threading.Event()
    proceed = threading.Event()

    class SlowStart(FakeDeveloper):
        def develop(self, dng, style, noise_filter, configdir, on_start = None):
            entered.set()
            proceed.wait(WAIT)

            return super().develop(dng, style, noise_filter, configdir, on_start)

    queue, finder, developer = build(developer = SlowStart(hold = True))
    queue.submit(job(1))
    assert entered.wait(WAIT)

    queue.pause()
    proceed.set()

    assert wait_for(lambda: developer.started == [1])
    assert wait_for(lambda: kill.sent(signal.SIGSTOP) == [developer.processes[1].pid])


def test_finished_process_is_not_signalled_on_pause(build, kill):
    queue, finder, developer = build()
    queue.submit(job(1))
    assert wait_for(lambda: queue.pending() == 0)

    queue.pause()
    queue.resume()

    assert kill.count() == 0


def test_pause_skips_reaped_process_but_signals_running(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True), workers = 2)
    queue.submit(job(1))
    queue.submit(job(2))
    assert wait_for(lambda: len(developer.started) == 2)
    developer.processes[1].returncode = 0

    queue.pause()

    assert kill.sent(signal.SIGSTOP) == [developer.processes[2].pid]
    developer.release.set()


def test_close_skips_reaped_process_but_signals_running(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True), workers = 2)
    queue.submit(job(1))
    queue.submit(job(2))
    assert wait_for(lambda: len(developer.started) == 2)
    developer.processes[1].returncode = 0
    developer.release.set()

    queue.close()

    assert kill.sent(signal.SIGTERM) == [developer.processes[2].pid]
    assert kill.sent(signal.SIGCONT) == [developer.processes[2].pid]


def test_close_drops_waiting_jobs(build, kill, caplog):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])
    queue.submit(job(2))
    queue.submit(job(3))

    with caplog.at_level(logging.INFO):
        closer = threading.Thread(target = queue.close, kwargs = {"timeout": 0.2}, daemon = True)
        closer.start()
        developer.release.set()
        closer.join(WAIT)

    assert not closer.is_alive()
    assert developer.started == [1]
    assert caplog.records


def test_close_sends_sigterm_then_sigcont_to_running(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])
    pid = developer.processes[1].pid

    queue.close(timeout = 0.2)

    assert kill.calls == [(pid, signal.SIGTERM), (pid, signal.SIGCONT)]


def test_close_signals_every_running_process(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True), workers = 2)
    queue.submit(job(1))
    queue.submit(job(2))
    assert wait_for(lambda: sorted(developer.started) == [1, 2])

    queue.close(timeout = 0.2)

    expected = {developer.processes[1].pid, developer.processes[2].pid}
    assert set(kill.sent(signal.SIGTERM)) == expected
    assert set(kill.sent(signal.SIGCONT)) == expected


def test_close_joins_workers(build, kill):
    queue, finder, developer = build(workers = 2)
    assert wait_for(lambda: sorted(developer.setups) == [0, 1])

    begin = time.monotonic()
    queue.close(timeout = 2.0)

    assert time.monotonic() - begin < 1.5


def test_close_waits_for_running_develop_up_to_timeout(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])

    begin = time.monotonic()
    queue.close(timeout = 0.3)
    elapsed = time.monotonic() - begin

    assert 0.2 <= elapsed < 1.5


def test_close_while_paused_wakes_idle_workers(build, kill):
    queue, finder, developer = build(workers = 2)
    queue.pause()
    queue.submit(job(1))

    begin = time.monotonic()
    queue.close(timeout = 2.0)

    assert time.monotonic() - begin < 1.5
    assert developer.started == []


def test_close_sends_sigcont_to_paused_running_process(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])
    pid = developer.processes[1].pid
    queue.pause()

    queue.close(timeout = 0.2)

    assert kill.calls[-2:] == [(pid, signal.SIGTERM), (pid, signal.SIGCONT)]


def test_close_is_idempotent(build, kill):
    queue, finder, developer = build(developer = FakeDeveloper(hold = True))
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])

    queue.close(timeout = 0.2)
    count = kill.count()
    queue.close(timeout = 0.2)

    assert kill.count() == count


def test_close_without_start_does_not_fail(build):
    queue, finder, developer = build(started = False)
    queue.submit(job(1))

    queue.close(timeout = 0.2)

    assert developer.started == []


def test_submit_after_close_is_ignored(build, kill):
    queue, finder, developer = build()
    queue.close(timeout = 1.0)

    queue.submit(job(1))

    assert queue.pending() == 0
    assert not wait_for(lambda: developer.started, timeout = 0.2)
    assert finder.calls == []


def test_listener_not_called_for_ignored_submit_after_close(build):
    queue, finder, developer = build()
    queue.close(timeout = 1.0)
    seen = []
    queue.add_listener(lambda: seen.append(1))

    queue.submit(job(1))

    assert seen == []


class RaisingKill(FakeKill):
    def __init__(self, error):
        super().__init__()
        self.error = error

    def __call__(self, pid, sig):
        super().__call__(pid, sig)
        raise self.error


def build_raising(made, error):
    queues, developers = made
    kill = RaisingKill(error)
    developer = FakeDeveloper(hold = True)
    queue = DevelopQueue(FakeFinder(), developer, workers = 1, kill = kill)
    queues.append(queue)
    developers.append(developer)
    queue.start()
    queue.submit(job(1))
    assert wait_for(lambda: developer.started == [1])

    return queue, developer, kill


def problems(caplog):
    return [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_pause_ignores_process_lookup_error(made, caplog):
    queue, developer, kill = build_raising(made, ProcessLookupError())

    with caplog.at_level(logging.DEBUG):
        queue.pause()

    assert kill.sent(signal.SIGSTOP) == [developer.processes[1].pid]
    assert problems(caplog) == []


def test_resume_ignores_process_lookup_error(made, caplog):
    queue, developer, kill = build_raising(made, ProcessLookupError())

    with caplog.at_level(logging.DEBUG):
        queue.pause()
        queue.resume()

    assert kill.sent(signal.SIGCONT) == [developer.processes[1].pid]
    assert problems(caplog) == []


def test_close_ignores_process_lookup_error(made, caplog):
    queue, developer, kill = build_raising(made, ProcessLookupError())

    with caplog.at_level(logging.DEBUG):
        queue.close(timeout = 0.2)

    assert kill.sent(signal.SIGTERM) == [developer.processes[1].pid]
    assert kill.sent(signal.SIGCONT) == [developer.processes[1].pid]
    assert problems(caplog) == []


def test_queue_keeps_working_after_process_lookup_error(made, caplog):
    queue, developer, kill = build_raising(made, ProcessLookupError())

    with caplog.at_level(logging.DEBUG):
        queue.pause()
        queue.resume()
        developer.release.set()
        queue.submit(job(2))
        assert wait_for(lambda: developer.finished == [1, 2])

    assert wait_for(lambda: queue.pending() == 0)
    assert problems(caplog) == []


def test_other_kill_errors_are_still_logged(made, caplog):
    queue, developer, kill = build_raising(made, PermissionError("denied"))

    with caplog.at_level(logging.DEBUG):
        queue.pause()
        queue.resume()

    assert len([r for r in problems(caplog) if r.levelno >= logging.ERROR]) == 2
