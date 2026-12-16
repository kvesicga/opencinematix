import logging
import os
import signal
import threading
from collections import deque, namedtuple

log = logging.getLogger(__name__)

Job = namedtuple("Job", ["start", "end", "style", "noise_filter"])


class DevelopQueue:
    def __init__(self, finder, developer, workers = 2, kill = os.killpg):
        self._finder = finder
        self._developer = developer
        self._workers = workers
        self._kill = kill
        self._cond = threading.Condition()
        self._waiting = deque()
        self._running = {}
        self._pending = 0
        self._paused = False
        self._closed = False
        self._listeners = []
        self._threads = []

    def start(self):
        with self._cond:
            if self._threads or self._closed:
                return
            for index in range(self._workers):
                thread = threading.Thread(
                    target = self._work, args = (index,), name = f"develop-{index}", daemon = True
                )
                self._threads.append(thread)
        for thread in self._threads:
            thread.start()

    def add_listener(self, callback):
        with self._cond:
            self._listeners.append(callback)

    def pending(self):
        with self._cond:
            return self._pending

    def submit(self, job):
        with self._cond:
            if self._closed:
                return
            self._waiting.append(job)
            self._pending += 1
            self._cond.notify()
        self._notify()

    def pause(self):
        with self._cond:
            if self._paused or self._closed:
                return
            self._paused = True
            for process in self._running.values():
                self._signal(process, signal.SIGSTOP)

    def resume(self):
        with self._cond:
            if not self._paused:
                return
            self._paused = False
            for process in self._running.values():
                self._signal(process, signal.SIGCONT)
            self._cond.notify_all()

    def close(self, timeout = 5.0):
        with self._cond:
            if self._closed:
                return
            self._closed = True
            dropped = len(self._waiting)
            self._waiting.clear()
            self._pending -= dropped
            for process in self._running.values():
                self._signal(process, signal.SIGTERM)
                self._signal(process, signal.SIGCONT)
            threads = list(self._threads)
            self._cond.notify_all()
        if dropped:
            log.info("Dropped %d waiting develop jobs", dropped)
            self._notify()
        for thread in threads:
            thread.join(timeout)

    def _signal(self, process, sig):
        if process.returncode is not None:
            return
        try:
            self._kill(process.pid, sig)
        except ProcessLookupError:
            pass
        except Exception:
            log.exception("Could not send signal %s to %s", sig, process.pid)

    def _notify(self):
        with self._cond:
            listeners = list(self._listeners)
        for callback in listeners:
            try:
                callback()
            except Exception:
                log.exception("Develop queue listener failed")

    def _work(self, index):
        try:
            configdir = self._developer.setup(index)
        except Exception:
            log.exception("Develop worker %d setup failed", index)
            return

        while True:
            with self._cond:
                while not self._closed and (self._paused or not self._waiting):
                    self._cond.wait()
                if self._closed:
                    return
                job = self._waiting.popleft()
            try:
                self._run(index, job, configdir)
            except Exception:
                log.exception("Develop job failed")
            finally:
                with self._cond:
                    self._running.pop(index, None)
                    self._pending -= 1
                self._notify()

    def _run(self, index, job, configdir):
        dng = self._finder.find(job.start, job.end)
        if dng is None:
            log.info("No DNG found for job %s", job)
            return

        def on_start(process):
            with self._cond:
                self._running[index] = process
                if self._closed:
                    self._signal(process, signal.SIGTERM)
                    self._signal(process, signal.SIGCONT)
                elif self._paused:
                    self._signal(process, signal.SIGSTOP)

        self._developer.develop(dng, job.style, job.noise_filter, configdir, on_start = on_start)
