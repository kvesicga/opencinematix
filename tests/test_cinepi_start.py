import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "cinepi-start.sh"
DEFAULT_MODE = "2028:1080:12:P"
TOOLS = ["dirname", "basename", "grep", "egrep", "sed", "awk", "cut", "tr",
         "head", "tail", "cat", "printf", "echo", "expr", "timeout", "env"]

CINEPI_STUB = """#!/bin/bash
for arg in "$@"; do
    printf '%s\\n' "$arg"
done
"""

REDIS_STUB = """#!/bin/bash
printf '%s\\n' "$*" >> "$STUB_DIR/redis-args"
if [ "${FAKE_REDIS_FAIL:-}" = "1" ]; then
    exit 1
fi
last="${@: -1}"
if [ "$last" = "mode" ]; then
    printf '%s\\n' "${FAKE_REDIS_MODE:-}"
fi
if [ "$last" = "cg_rb" ] && [ "$1" != "set" ] && [ "$1" != "publish" ]; then
    printf '%s\\n' "${FAKE_REDIS_CG_RB:-}"
fi
exit 0
"""


def write_stub(directory, name, body):
    path = directory / name
    path.write_text(body)
    path.chmod(0o755)


@pytest.fixture
def stubs(tmp_path):
    directory = tmp_path / "stubs"
    directory.mkdir()
    write_stub(directory, "cinepi-raw", CINEPI_STUB)
    write_stub(directory, "redis-cli", REDIS_STUB)
    return directory


def run_script(stubs, path = None, env = None, args = ()):
    base = {
        "PATH": path if path is not None else str(stubs),
        "STUB_DIR": str(stubs),
        "HOME": str(stubs),
    }
    base.update(env or {})
    result = subprocess.run(
        ["/bin/bash", str(SCRIPT), *args],
        env = base, capture_output = True, text = True, timeout = 20,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


def option(argv, name):
    return argv[argv.index(name) + 1]


def run_with_redis(stubs, value, env = None, args = ()):
    merged = {"FAKE_REDIS_MODE": value}
    merged.update(env or {})
    return run_script(stubs, env = merged, args = args)


def test_mode_is_read_from_redis(stubs):
    argv = run_with_redis(stubs, "2028:1520:12:P")
    assert option(argv, "--mode") == "2028:1520:12:P"
    assert option(argv, "--width") == "2028"
    assert option(argv, "--height") == "1520"


def test_unpacked_mode_is_read_from_redis(stubs):
    argv = run_with_redis(stubs, "4056:3040:12:U")
    assert option(argv, "--mode") == "4056:3040:12:U"
    assert option(argv, "--width") == "4056"
    assert option(argv, "--height") == "3040"


def test_redis_is_asked_for_the_mode_key(stubs):
    run_with_redis(stubs, "2028:1520:12:P")
    asked = (stubs / "redis-args").read_text().split()
    assert asked[-1] == "mode"


def test_environment_mode_wins_over_redis(stubs):
    argv = run_with_redis(stubs, "2028:1520:12:P", env = {"CAM_MODE": "4056:3040:12:P"})
    assert option(argv, "--mode") == "4056:3040:12:P"
    assert option(argv, "--width") == "4056"
    assert option(argv, "--height") == "3040"


def test_environment_mode_is_not_validated_against_redis_shape(stubs):
    argv = run_with_redis(stubs, "2028:1520:12:P", env = {"CAM_MODE": "1332:990:10:P"})
    assert option(argv, "--mode") == "1332:990:10:P"
    assert option(argv, "--width") == "1332"
    assert option(argv, "--height") == "990"


def test_explicit_width_and_height_win_over_redis_mode(stubs):
    argv = run_with_redis(
        stubs, "2028:1520:12:P", env = {"CAM_WIDTH": "1000", "CAM_HEIGHT": "500"}
    )
    assert option(argv, "--mode") == "2028:1520:12:P"
    assert option(argv, "--width") == "1000"
    assert option(argv, "--height") == "500"


def test_explicit_width_only_keeps_mode_height(stubs):
    argv = run_with_redis(stubs, "2028:1520:12:P", env = {"CAM_WIDTH": "1000"})
    assert option(argv, "--width") == "1000"
    assert option(argv, "--height") == "1520"


def test_explicit_height_only_keeps_mode_width(stubs):
    argv = run_with_redis(stubs, "4056:3040:12:P", env = {"CAM_HEIGHT": "500"})
    assert option(argv, "--width") == "4056"
    assert option(argv, "--height") == "500"


def test_explicit_size_wins_over_environment_mode(stubs):
    argv = run_script(
        stubs,
        env = {"CAM_MODE": "4056:3040:12:P", "CAM_WIDTH": "10", "CAM_HEIGHT": "20"},
    )
    assert option(argv, "--width") == "10"
    assert option(argv, "--height") == "20"


@pytest.mark.parametrize("value", [
    "",
    "2028x1520x12",
    "2028:1520:12",
    "2028:1520:12:X",
    "a:b:c:P",
    "2028:1520:12:P extra",
    "2028:1520:12:P; rm -rf /",
    "2028:1520:12:P:1",
    ":1520:12:P",
    "2028:1520:12:p",
    "(nil)",
])
def test_malformed_redis_value_falls_back_to_default(stubs, value):
    argv = run_with_redis(stubs, value)
    assert option(argv, "--mode") == DEFAULT_MODE
    assert option(argv, "--width") == "2028"
    assert option(argv, "--height") == "1080"


def test_failing_redis_cli_falls_back_to_default(stubs):
    argv = run_script(stubs, env = {"FAKE_REDIS_FAIL": "1"})
    assert option(argv, "--mode") == DEFAULT_MODE
    assert option(argv, "--width") == "2028"
    assert option(argv, "--height") == "1080"


def test_missing_redis_cli_falls_back_to_default(stubs, tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in TOOLS:
        found = shutil.which(name)
        if found:
            (tools / name).symlink_to(found)
    (tools / "cinepi-raw").symlink_to(stubs / "cinepi-raw")
    argv = run_script(stubs, path = str(tools))
    assert option(argv, "--mode") == DEFAULT_MODE
    assert option(argv, "--width") == "2028"
    assert option(argv, "--height") == "1080"


def test_extra_arguments_are_passed_through_last(stubs):
    argv = run_with_redis(stubs, "2028:1520:12:P", args = ("-t", "5000"))
    assert argv[-2:] == ["-t", "5000"]
    assert option(argv, "--mode") == "2028:1520:12:P"


def test_other_options_are_unchanged(stubs):
    argv = run_with_redis(stubs, "2028:1520:12:P")
    assert option(argv, "--cam-port") == "cam0"
    assert option(argv, "--lores-width") == "1280"
    assert option(argv, "--lores-height") == "720"
    assert option(argv, "-p") == "0,30,1920,1020"
    assert option(argv, "-t") == "0"


def redis_calls(stubs):
    path = stubs / "redis-args"
    return path.read_text().splitlines() if path.exists() else []


def test_empty_cg_rb_is_seeded_and_published(stubs):
    run_script(stubs, env = {"FAKE_REDIS_CG_RB": ""})
    calls = redis_calls(stubs)
    assert "set cg_rb 3.5,1.5" in calls
    assert "publish cp_controls cg_rb" in calls
    assert calls.index("set cg_rb 3.5,1.5") < calls.index("publish cp_controls cg_rb")


def test_cg_rb_seed_does_not_change_mode(stubs):
    argv = run_script(stubs, env = {"FAKE_REDIS_CG_RB": "", "FAKE_REDIS_MODE": "2028:1520:12:P"})
    assert option(argv, "--mode") == "2028:1520:12:P"


def test_existing_cg_rb_is_kept(stubs):
    run_script(stubs, env = {"FAKE_REDIS_CG_RB": "2.0,1.1"})
    calls = redis_calls(stubs)
    assert "get cg_rb" in " ".join(calls).replace("--raw ", "")
    assert not [c for c in calls if c.startswith("set ") or c.startswith("publish ")]


def test_cg_rb_is_seeded_even_with_environment_mode(stubs):
    run_script(stubs, env = {"FAKE_REDIS_CG_RB": "", "CAM_MODE": "4056:3040:12:P"})
    assert "set cg_rb 3.5,1.5" in redis_calls(stubs)


def test_failing_redis_cli_still_starts_cinepi(stubs):
    argv = run_script(stubs, env = {"FAKE_REDIS_FAIL": "1"})
    assert option(argv, "--cam-port") == "cam0"
    assert option(argv, "-t") == "0"
