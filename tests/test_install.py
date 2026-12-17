import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
STAGES = ["preflight", "packages", "groups", "boot", "media", "cinepi", "console", "verify"]
PACKAGES = {
    "darktable", "python3-opencv", "python3-pil", "python3-numpy",
    "python3-yaml", "fonts-dejavu-core", "exfatprogs",
}
UNIT = "opencinematix-console.service"
RULES = "99-opencinematix-media.rules"
RULE_LINE = 'ACTION=="add", SUBSYSTEM=="block", ENV{ID_FS_LABEL}=="RAW", ENV{SYSTEMD_WANTS}+="media-RAW.mount"'
REAL_ID = shutil.which("id")
REAL_UNAME = shutil.which("uname")

SUDO_STUB = """#!/bin/bash
printf 'sudo %s\\n' "$*" >> "$STUB_DIR/calls"
if [ "$1" = "python3" ]; then
    exit 0
fi
exec "$@"
"""

LOGGING_STUB = """#!/bin/bash
printf '%s %s\\n' "$(basename "$0")" "$*" >> "$STUB_DIR/calls"
exit 0
"""

ID_STUB = f"""#!/bin/bash
if [ "$1" = "-u" ]; then
    printf '%s\\n' "${{FAKE_UID:-1000}}"
    exit 0
fi
if [ "$1" = "-un" ]; then
    printf '%s\\n' "${{FAKE_USER:-camuser}}"
    exit 0
fi
exec {REAL_ID} "$@"
"""

UNAME_STUB = f"""#!/bin/bash
if [ "$1" = "-m" ]; then
    printf '%s\\n' "${{FAKE_ARCH:-aarch64}}"
    exit 0
fi
exec {REAL_UNAME} "$@"
"""

RECORD_STUB = """#!/bin/bash
printf 'ran %s cwd=%s\\n' "$(basename "$0")" "$PWD" >> "$STUB_DIR/calls"
exit 0
"""


def write_stub(directory, name, body):
    path = directory / name
    path.write_text(body)
    path.chmod(0o755)
    return path


@pytest.fixture
def stubs(tmp_path):
    directory = tmp_path / "stubs"
    directory.mkdir()
    write_stub(directory, "sudo", SUDO_STUB)
    write_stub(directory, "apt-get", LOGGING_STUB)
    write_stub(directory, "usermod", LOGGING_STUB)
    write_stub(directory, "systemctl", LOGGING_STUB)
    write_stub(directory, "udevadm", LOGGING_STUB)
    write_stub(directory, "id", ID_STUB)
    write_stub(directory, "uname", UNAME_STUB)
    write_stub(directory, "build-stub", RECORD_STUB)
    write_stub(directory, "pytest-stub", RECORD_STUB)
    return directory


@pytest.fixture
def repo(tmp_path):
    root = (tmp_path / "fake" / "checkout").resolve()
    (root / "scripts").mkdir(parents=True)
    (root / "services").mkdir()
    script = REPO / "scripts" / "install.sh"
    if script.exists():
        shutil.copy(script, root / "scripts" / "install.sh")
    shutil.copy(REPO / "scripts" / "console-mode.py", root / "scripts" / "console-mode.py")
    shutil.copy(REPO / "services" / UNIT, root / "services" / UNIT)
    if (REPO / "services" / RULES).exists():
        shutil.copy(REPO / "services" / RULES, root / "services" / RULES)
    return root


@pytest.fixture
def system(tmp_path):
    paths = {
        "boot": tmp_path / "boot",
        "systemd": tmp_path / "systemd",
        "udev": tmp_path / "udev",
        "media": tmp_path / "media" / "RAW",
        "fstab": tmp_path / "fstab",
        "os_release": tmp_path / "os-release",
    }
    paths["boot"].mkdir()
    paths["systemd"].mkdir()
    paths["udev"].mkdir()
    paths["fstab"].write_text("")
    paths["os_release"].write_text('PRETTY_NAME="Debian"\nVERSION_CODENAME=bookworm\n')
    return paths


@pytest.fixture
def env(tmp_path, stubs, system):
    return {
        "PATH": f"{stubs}:{os.environ['PATH']}",
        "STUB_DIR": str(stubs),
        "HOME": str(tmp_path),
        "USER": "alice",
        "BOOT_DIR": str(system["boot"]),
        "FSTAB": str(system["fstab"]),
        "SYSTEMD_DIR": str(system["systemd"]),
        "UDEV_DIR": str(system["udev"]),
        "MEDIA_DIR": str(system["media"]),
        "INSTALL_USER": "alice",
        "OS_RELEASE": str(system["os_release"]),
        "BUILD_SCRIPT": str(stubs / "build-stub"),
        "PYTEST_CMD": str(stubs / "pytest-stub"),
    }


def run_install(repo, env, *args, extra = None, drop = ()):
    merged = dict(env)
    merged.update(extra or {})
    for name in drop:
        merged.pop(name, None)
    return subprocess.run(
        ["/bin/bash", str(repo / "scripts" / "install.sh"), *args],
        env = merged, capture_output = True, text = True, timeout = 20, cwd = str(repo),
    )


def calls(stubs):
    path = stubs / "calls"
    return path.read_text().splitlines() if path.exists() else []


def sudo_calls(stubs):
    return [line[5:] for line in calls(stubs) if line.startswith("sudo ")]


def test_script_passes_bash_syntax_check():
    result = subprocess.run(
        ["bash", "-n", str(REPO / "scripts" / "install.sh")],
        capture_output = True, text = True, timeout = 20,
    )
    assert result.returncode == 0, result.stderr


def test_list_prints_stages_in_order(repo, env, stubs):
    result = run_install(repo, env, "list")
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == STAGES
    assert len(result.stdout.splitlines()) == len(STAGES)


def test_list_runs_nothing(repo, env, stubs):
    run_install(repo, env, "list")
    assert calls(stubs) == []


def test_unknown_stage_fails_with_message(repo, env, stubs):
    result = run_install(repo, env, "foo")
    assert result.returncode != 0
    assert "unknown stage" in result.stderr
    assert calls(stubs) == []


def test_unknown_stage_after_valid_one_runs_nothing(repo, env, stubs):
    result = run_install(repo, env, "groups", "foo")
    assert result.returncode != 0
    assert "unknown stage" in result.stderr
    assert calls(stubs) == []


def test_named_stages_run_only_those(repo, env, stubs):
    result = run_install(repo, env, "groups")
    assert result.returncode == 0, result.stderr
    assert sudo_calls(stubs) == ["usermod -aG gpio,i2c,video alice"]
    assert not [line for line in calls(stubs) if "apt-get" in line]


def test_named_stages_run_in_given_order(repo, env, stubs):
    result = run_install(repo, env, "groups", "packages")
    assert result.returncode == 0, result.stderr
    seen = [line for line in calls(stubs) if line.startswith("sudo ")]
    usermod = next(i for i, line in enumerate(seen) if "usermod" in line)
    apt = next(i for i, line in enumerate(seen) if "apt-get" in line)
    assert usermod < apt


def test_no_arguments_runs_all_stages_in_order(repo, env, stubs):
    result = run_install(repo, env)
    assert result.returncode == 0, result.stderr
    log = calls(stubs)

    def first(fragment):
        return next(i for i, line in enumerate(log) if fragment in line)

    order = [
        first("sudo apt-get update"),
        first("sudo usermod"),
        first("system_config.py config-txt"),
        first("sudo mkdir"),
        first("ran build-stub"),
        first("sudo systemctl daemon-reload"),
        first("ran pytest-stub"),
    ]
    assert order == sorted(order)
    assert len(set(order)) == len(order)


def test_preflight_passes_on_bookworm_aarch64_non_root(repo, env, stubs):
    result = run_install(repo, env, "preflight")
    assert result.returncode == 0, result.stderr


def test_preflight_fails_on_wrong_architecture(repo, env, stubs):
    result = run_install(repo, env, "preflight", extra = {"FAKE_ARCH": "x86_64"})
    assert result.returncode != 0
    assert result.stderr.strip()


def test_preflight_fails_on_armv7(repo, env, stubs):
    result = run_install(repo, env, "preflight", extra = {"FAKE_ARCH": "armv7l"})
    assert result.returncode != 0


@pytest.mark.parametrize("codename", ["bullseye", "trixie"])
def test_preflight_fails_on_other_release(repo, env, stubs, system, codename):
    system["os_release"].write_text(f"VERSION_CODENAME={codename}\n")
    result = run_install(repo, env, "preflight")
    assert result.returncode != 0
    assert result.stderr.strip()


def test_preflight_fails_as_root(repo, env, stubs):
    result = run_install(repo, env, "preflight", extra = {"FAKE_UID": "0"})
    assert result.returncode != 0
    assert "root" in result.stderr.lower()


def test_failed_preflight_stops_later_stages(repo, env, stubs):
    result = run_install(repo, env, "preflight", "packages", extra = {"FAKE_ARCH": "x86_64"})
    assert result.returncode != 0
    assert calls(stubs) == []


def test_packages_updates_then_installs_in_one_call(repo, env, stubs):
    result = run_install(repo, env, "packages")
    assert result.returncode == 0, result.stderr
    sudo = sudo_calls(stubs)
    installs = [line for line in sudo if line.startswith("apt-get install")]
    assert "apt-get update" in sudo
    assert len(installs) == 1
    assert sudo.index("apt-get update") < sudo.index(installs[0])
    words = installs[0].split()
    assert words[:4] == ["apt-get", "install", "-y", "--no-install-recommends"]
    assert set(words[4:]) == PACKAGES


def test_groups_adds_install_user(repo, env, stubs):
    result = run_install(repo, env, "groups", extra = {"INSTALL_USER": "bob"})
    assert result.returncode == 0, result.stderr
    assert sudo_calls(stubs) == ["usermod -aG gpio,i2c,video bob"]


def test_groups_user_defaults_to_environment_user(repo, env, stubs):
    result = run_install(repo, env, "groups", extra = {"USER": "carol"}, drop = ["INSTALL_USER"])
    assert result.returncode == 0, result.stderr
    assert sudo_calls(stubs) == ["usermod -aG gpio,i2c,video carol"]


def test_groups_user_falls_back_to_id_when_user_unset(repo, env, stubs):
    result = run_install(repo, env, "groups", drop = ["USER", "INSTALL_USER"])
    assert result.returncode == 0, result.stderr
    assert "unbound variable" not in result.stderr
    assert sudo_calls(stubs) == ["usermod -aG gpio,i2c,video camuser"]


def test_media_user_falls_back_to_id_when_user_unset(repo, env, stubs, system):
    result = run_install(repo, env, "media", drop = ["USER", "INSTALL_USER"])
    assert result.returncode == 0, result.stderr
    assert "unbound variable" not in result.stderr
    fstab = [line for line in sudo_calls(stubs) if " fstab " in line]
    assert len(fstab) == 1
    assert fstab[0].endswith("--user camuser")


def test_boot_configures_config_txt_and_cmdline(repo, env, stubs, system):
    result = run_install(repo, env, "boot")
    assert result.returncode == 0, result.stderr
    tool = f"{repo}/scripts/system_config.py"
    assert sudo_calls(stubs) == [
        f"python3 {tool} config-txt {system['boot']}/config.txt",
        f"python3 {tool} cmdline {system['boot']}/cmdline.txt",
    ]


def test_boot_dir_defaults_to_boot_firmware(repo, env, stubs):
    result = run_install(repo, env, "boot", drop = ["BOOT_DIR"])
    assert result.returncode == 0, result.stderr
    joined = "\n".join(sudo_calls(stubs))
    assert "config-txt /boot/firmware/config.txt" in joined
    assert "cmdline /boot/firmware/cmdline.txt" in joined


def test_media_creates_mount_point_and_updates_fstab(repo, env, stubs, system):
    result = run_install(repo, env, "media")
    assert result.returncode == 0, result.stderr
    tool = f"{repo}/scripts/system_config.py"
    assert sudo_calls(stubs) == [
        f"mkdir -p {system['media']}",
        f"python3 {tool} fstab {system['fstab']} --user alice",
        f"install -m 0644 {repo}/services/{RULES} {system['udev']}/{RULES}",
        "udevadm control --reload",
    ]
    assert system["media"].is_dir()


def test_media_uses_install_user_for_fstab(repo, env, stubs):
    result = run_install(repo, env, "media", extra = {"INSTALL_USER": "bob"})
    assert result.returncode == 0, result.stderr
    fstab = [line for line in sudo_calls(stubs) if " fstab " in line]
    assert len(fstab) == 1
    assert fstab[0].endswith("--user bob")


def test_media_rule_file_in_repository_has_exactly_one_rule():
    path = REPO / "services" / RULES
    assert path.is_file()
    rules = [
        line.strip() for line in path.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert rules == [RULE_LINE]


def test_media_installs_rule_file_with_repository_content(repo, env, stubs, system):
    result = run_install(repo, env, "media")
    assert result.returncode == 0, result.stderr
    installed = system["udev"] / RULES
    assert installed.is_file()
    assert installed.read_text() == (REPO / "services" / RULES).read_text()


def test_media_installs_rule_then_reloads_udev_after_fstab(repo, env, stubs, system):
    result = run_install(repo, env, "media")
    assert result.returncode == 0, result.stderr
    sudo = sudo_calls(stubs)
    mkdir = next(i for i, line in enumerate(sudo) if line.startswith("mkdir"))
    fstab = next(i for i, line in enumerate(sudo) if " fstab " in line)
    rule = next(i for i, line in enumerate(sudo) if line.startswith("install") and RULES in line)
    reload_index = sudo.index("udevadm control --reload")
    assert mkdir < fstab < rule < reload_index


def test_media_twice_leaves_same_single_rule_file(repo, env, stubs, system):
    run_install(repo, env, "media")
    first = (system["udev"] / RULES).read_text()
    result = run_install(repo, env, "media")
    assert result.returncode == 0, result.stderr
    assert (system["udev"] / RULES).read_text() == first
    assert [p.name for p in system["udev"].iterdir()] == [RULES]


def test_cinepi_runs_build_script(repo, env, stubs):
    result = run_install(repo, env, "cinepi")
    assert result.returncode == 0, result.stderr
    assert [line for line in calls(stubs) if line.startswith("ran build-stub")]


def test_cinepi_failure_fails_install(repo, env, stubs):
    failing = write_stub(stubs, "failing-build", "#!/bin/bash\nexit 3\n")
    result = run_install(repo, env, "cinepi", extra = {"BUILD_SCRIPT": str(failing)})
    assert result.returncode != 0


def test_console_writes_unit_for_repository_path(repo, env, stubs, system):
    result = run_install(repo, env, "console")
    assert result.returncode == 0, result.stderr
    installed = system["systemd"] / UNIT
    original = (REPO / "services" / UNIT).read_text()
    assert installed.read_text() == original.replace("/home/dev/opencinematix", str(repo))
    text = installed.read_text()
    assert f"ExecStart=/usr/bin/python3 {repo}/scripts/console-mode.py graphics" in text
    assert f"ExecStop=/usr/bin/python3 {repo}/scripts/console-mode.py text" in text
    assert "/home/dev/opencinematix" not in text


@pytest.fixture
def special_repo(tmp_path):
    root = (tmp_path / "a&b|c" / "repo").resolve()
    (root / "scripts").mkdir(parents=True)
    (root / "services").mkdir()
    shutil.copy(REPO / "scripts" / "install.sh", root / "scripts" / "install.sh")
    shutil.copy(REPO / "scripts" / "console-mode.py", root / "scripts" / "console-mode.py")
    shutil.copy(REPO / "services" / UNIT, root / "services" / UNIT)
    return root


def test_console_unit_names_repository_path_with_special_characters(special_repo, env, stubs, system):
    result = run_install(special_repo, env, "console")
    assert result.returncode == 0, result.stderr
    text = (system["systemd"] / UNIT).read_text()
    assert f"ExecStart=/usr/bin/python3 {special_repo}/scripts/console-mode.py graphics" in text
    assert f"ExecStop=/usr/bin/python3 {special_repo}/scripts/console-mode.py text" in text
    assert "/home/dev/opencinematix" not in text
    original = (REPO / "services" / UNIT).read_text()
    assert text == original.replace("/home/dev/opencinematix", str(special_repo))


def test_console_unrenderable_unit_leaves_nothing_behind(repo, env, stubs, system):
    (repo / "services" / UNIT).unlink()
    result = run_install(repo, env, "console")
    assert result.returncode != 0
    assert list(system["systemd"].iterdir()) == []
    assert not [line for line in sudo_calls(stubs) if "enable" in line]


def test_console_failed_render_keeps_existing_unit(repo, env, stubs, system):
    existing = system["systemd"] / UNIT
    existing.write_text("old unit\n")
    (repo / "services" / UNIT).unlink()
    result = run_install(repo, env, "console")
    assert result.returncode != 0
    assert existing.read_text() == "old unit\n"


def test_console_reloads_and_enables_unit_in_order(repo, env, stubs):
    result = run_install(repo, env, "console")
    assert result.returncode == 0, result.stderr
    sudo = sudo_calls(stubs)
    reload_index = sudo.index("systemctl daemon-reload")
    enable_index = sudo.index(f"systemctl enable --now {UNIT}")
    assert reload_index < enable_index


def test_console_twice_leaves_same_file(repo, env, stubs, system):
    run_install(repo, env, "console")
    first = (system["systemd"] / UNIT).read_text()
    result = run_install(repo, env, "console")
    assert result.returncode == 0, result.stderr
    assert (system["systemd"] / UNIT).read_text() == first
    assert [p.name for p in system["systemd"].iterdir()] == [UNIT]


def test_verify_runs_tests_in_repository(repo, env, stubs):
    result = run_install(repo, env, "verify")
    assert result.returncode == 0, result.stderr
    assert f"ran pytest-stub cwd={repo}" in calls(stubs)


def test_verify_ends_with_reboot_notice(repo, env, stubs):
    result = run_install(repo, env, "verify")
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert "reboot" in lines[-1].lower()


def test_verify_fails_when_tests_fail(repo, env, stubs):
    failing = write_stub(stubs, "failing-pytest", "#!/bin/bash\nexit 1\n")
    result = run_install(repo, env, "verify", extra = {"PYTEST_CMD": str(failing)})
    assert result.returncode != 0
