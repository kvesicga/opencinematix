import shutil
import socket
import subprocess
import time
import uuid
from collections import namedtuple

import pytest
import redis

from control.redis_client import RedisClient

REDIS_SERVER = "/usr/bin/redis-server"
START_ATTEMPTS = 5
START_TIMEOUT = 5.0

RedisServer = namedtuple("RedisServer", ["host", "port"])
Channels = namedtuple("Channels", ["controls", "stats"])


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))

        return s.getsockname()[1]


def _wait_for_ping(host, port, process):
    deadline = time.monotonic() + START_TIMEOUT

    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False

        try:
            r = redis.Redis(host = host, port = port)

            try:
                if r.ping():
                    return r.info("server")["process_id"] == process.pid
            finally:
                r.close()
        except redis.exceptions.RedisError:
            time.sleep(0.05)

    return False


def _stop(process):
    process.terminate()

    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


@pytest.fixture(scope = "session")
def redis_server(tmp_path_factory):
    binary = shutil.which("redis-server") or REDIS_SERVER

    if not shutil.which(binary):
        pytest.skip("redis-server not installed")

    host = "127.0.0.1"
    workdir = tmp_path_factory.mktemp("redis")

    for _ in range(START_ATTEMPTS):
        port = _free_port()
        process = subprocess.Popen([binary,
                                    "--port", str(port),
                                    "--bind", host,
                                    "--save", "",
                                    "--appendonly", "no",
                                    "--dir", str(workdir)],
                                   stdout = subprocess.DEVNULL,
                                   stderr = subprocess.DEVNULL)

        if _wait_for_ping(host, port, process):
            break

        _stop(process)
    else:
        pytest.fail("could not start a private redis-server")

    yield RedisServer(host, port)

    _stop(process)


@pytest.fixture
def redis_db(redis_server):
    r = redis.Redis(host = redis_server.host,
                    port = redis_server.port,
                    decode_responses = True)

    r.flushdb()
    yield r
    r.flushdb()
    r.close()


@pytest.fixture
def channels():
    return Channels(f"test_controls_{uuid.uuid4().hex}",
                    f"test_stats_{uuid.uuid4().hex}")


@pytest.fixture
def make_client(redis_server, redis_db, channels):
    clients = []

    def factory(**kwargs):
        kwargs.setdefault("channel", channels.controls)
        kwargs.setdefault("stats_channel", channels.stats)

        c = RedisClient(host = redis_server.host,
                        port = redis_server.port,
                        **kwargs)
        clients.append(c)

        return c

    yield factory

    for c in clients:
        c.close()
