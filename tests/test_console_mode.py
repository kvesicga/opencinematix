import configparser
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "console-mode.py"
UNIT = ROOT / "services" / "opencinematix-console.service"
KDSETMODE = 0x4B3A


@pytest.fixture
def module():
    spec = importlib.util.spec_from_file_location("console_mode", SCRIPT)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.fixture
def tty(tmp_path):
    path = tmp_path / "tty1"
    path.write_bytes(b"")
    return str(path)


@pytest.fixture
def ioctls(module, monkeypatch):
    calls = []
    monkeypatch.setattr(module.fcntl, "ioctl", lambda fd, request, arg = 0: calls.append((fd, request, arg)))
    return calls


def test_graphics_sets_kdsetmode_to_one(module, ioctls, tty):
    module.set_mode("graphics", tty)

    assert [(r, a) for _, r, a in ioctls] == [(KDSETMODE, 1)]


def test_text_sets_kdsetmode_to_zero(module, ioctls, tty):
    module.set_mode("text", tty)

    assert [(r, a) for _, r, a in ioctls] == [(KDSETMODE, 0)]


def test_set_mode_closes_the_fd(module, ioctls, tty):
    module.set_mode("graphics", tty)

    with pytest.raises(OSError):
        os.fstat(ioctls[0][0])


def test_set_mode_closes_the_fd_when_ioctl_fails(module, monkeypatch, tty):
    seen = []

    def fail(fd, request, arg = 0):
        seen.append(fd)
        raise OSError(1, "denied")

    monkeypatch.setattr(module.fcntl, "ioctl", fail)

    with pytest.raises(OSError):
        module.set_mode("graphics", tty)

    with pytest.raises(OSError):
        os.fstat(seen[0])


def test_set_mode_opens_with_rdwr_and_noctty(module, ioctls, tty, monkeypatch):
    opened = []
    real = os.open

    def spy(path, flags, *args, **kwargs):
        opened.append((str(path), flags))
        return real(path, flags, *args, **kwargs)

    monkeypatch.setattr(module.os, "open", spy)

    module.set_mode("text", tty)

    assert opened == [(tty, os.O_RDWR | os.O_NOCTTY)]


def test_default_tty_is_tty1(module, ioctls, monkeypatch):
    opened = []

    def fake_open(path, flags, *args, **kwargs):
        opened.append(str(path))
        return real(os.devnull, os.O_RDONLY)

    real = os.open
    monkeypatch.setattr(module.os, "open", fake_open)

    module.set_mode("graphics")

    assert opened == ["/dev/tty1"]


def test_invalid_mode_raises_before_opening(module, ioctls, tty, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("opened")

    monkeypatch.setattr(module.os, "open", forbidden)

    with pytest.raises(ValueError):
        module.set_mode("bogus", tty)

    assert ioctls == []


def test_missing_tty_raises_oserror(module, ioctls, tmp_path):
    with pytest.raises(OSError):
        module.set_mode("graphics", str(tmp_path / "nodir" / "tty1"))


def test_main_graphics_returns_zero(module, ioctls, tty):
    assert module.main(["graphics", tty]) == 0
    assert [(r, a) for _, r, a in ioctls] == [(KDSETMODE, 1)]


def test_main_text_returns_zero(module, ioctls, tty):
    assert module.main(["text", tty]) == 0
    assert [(r, a) for _, r, a in ioctls] == [(KDSETMODE, 0)]


def test_main_mode_only_uses_default_tty(module, monkeypatch):
    calls = []
    monkeypatch.setattr(module, "set_mode", lambda *args: calls.append(args))

    assert module.main(["graphics"]) == 0
    assert calls and calls[0][0] == "graphics"
    assert len(calls[0]) == 1 or calls[0][1] == "/dev/tty1"


@pytest.mark.parametrize("argv", [[], ["graphics", "/dev/tty1", "extra"], ["bogus"], ["bogus", "/dev/tty1"]])
def test_main_wrong_arguments_print_usage_and_return_two(module, ioctls, capsys, argv):
    assert module.main(argv) == 2

    captured = capsys.readouterr()
    assert captured.err.strip() != ""
    assert captured.out == ""
    assert ioctls == []


def test_main_oserror_prints_error_and_returns_one(module, ioctls, capsys, tmp_path):
    assert module.main(["graphics", str(tmp_path / "nodir" / "tty1")]) == 1

    assert "nodir" in capsys.readouterr().err


def test_main_ioctl_error_returns_one(module, monkeypatch, capsys, tty):
    def fail(fd, request, arg = 0):
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr(module.fcntl, "ioctl", fail)

    assert module.main(["graphics", tty]) == 1
    assert "not permitted" in capsys.readouterr().err


def test_script_without_arguments_exits_two():
    result = subprocess.run(
        [sys.executable, str(SCRIPT)], capture_output = True, text = True
    )

    assert result.returncode == 2
    assert "usage" in result.stderr.lower()


def test_script_with_missing_tty_exits_one(tmp_path):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "text", str(tmp_path / "nodir" / "tty1")],
        capture_output = True, text = True,
    )

    assert result.returncode == 1


@pytest.fixture
def unit():
    parser = configparser.ConfigParser(strict = False, interpolation = None)
    parser.optionxform = str
    parser.read(UNIT)
    return parser


def test_unit_starts_after_getty_on_tty1(unit):
    assert "getty@tty1.service" in unit["Unit"]["After"].split()


def test_unit_is_oneshot_and_remains_after_exit(unit):
    assert unit["Service"]["Type"] == "oneshot"
    assert unit["Service"]["RemainAfterExit"] == "yes"


def test_unit_start_sets_graphics(unit):
    command = unit["Service"]["ExecStart"]

    assert command.endswith("console-mode.py graphics")
    assert "/usr/bin/python3" in command.split()


def test_unit_stop_sets_text(unit):
    command = unit["Service"]["ExecStop"]

    assert command.endswith("console-mode.py text")
    assert "/usr/bin/python3" in command.split()


def test_unit_is_wanted_by_multi_user_target(unit):
    assert unit["Install"]["WantedBy"] == "multi-user.target"
