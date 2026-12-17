import importlib.util
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "system_config.py"

BEGIN = "# BEGIN opencinematix"
END = "# END opencinematix"
BLOCK = (
    "# BEGIN opencinematix\n"
    "[all]\n"
    "dtparam=i2c_arm=on\n"
    "dtparam=i2c_arm_baudrate=400000\n"
    "dtoverlay=imx477,cam0\n"
    "dtoverlay=disable-bt\n"
    "disable_splash=1\n"
    "avoid_warnings=1\n"
    "hdmi_ignore_cec_init=1\n"
    "# END opencinematix\n"
)

PI_CONFIG = (
    "# For more options see the documentation\n"
    "dtparam=audio=on\n"
    "camera_auto_detect=1\n"
    "display_auto_detect=1\n"
    "auto_initramfs=1\n"
    "dtoverlay=vc4-kms-v3d\n"
    "max_framebuffers=2\n"
    "\n"
    "[cm4]\n"
    "otg_mode=1\n"
    "\n"
    "[all]\n"
    "enable_uart=1\n"
)

REAL_CMDLINE = (
    "coherent_pool=1M 8250.nr_uarts=1 snd_bcm2835.enable_headphones=0 "
    "cgroup_disable=memory console=ttyAMA0,115200 console=tty1 "
    "root=PARTUUID=35fbf819-02 rootfstype=ext4 fsck.repair=yes rootwait "
    "quiet splash loglevel=3 video=HDMI-A-1:1920x1080@60\n"
)

MANAGED = [
    "isolcpus=managed_irq,domain,3",
    "nohz_full=3",
    "rcu_nocbs=3",
    "irqaffinity=0-2",
    "vt.global_cursor_default=0",
    "logo.nologo",
    "quiet",
    "loglevel=1",
]

FSTAB_LINE = (
    "LABEL=RAW  /media/RAW  exfat  "
    "uid=dev,gid=dev,nofail,x-systemd.device-timeout=5  0  0\n"
)

FSTAB = (
    "proc            /proc           proc    defaults          0       0\n"
    "PARTUUID=35fbf819-01  /boot/firmware  vfat    defaults          0       2\n"
    "PARTUUID=35fbf819-02  /               ext4    defaults,noatime  0       1\n"
    "# a comment about /media/RAW\n"
)


@pytest.fixture(scope = "module")
def sc():
    spec = importlib.util.spec_from_file_location("system_config", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestConfigTxt:
    def test_appends_block_to_real_config(self, sc):
        assert sc.config_txt(PI_CONFIG) == PI_CONFIG + "\n" + BLOCK

    def test_empty_text(self, sc):
        assert sc.config_txt("") == "\n" + BLOCK

    def test_text_without_trailing_newline(self, sc):
        assert sc.config_txt("[all]\nenable_uart=1") == "[all]\nenable_uart=1\n" + BLOCK

    def test_idempotent(self, sc):
        once = sc.config_txt(PI_CONFIG)
        assert sc.config_txt(once) == once

    def test_managed_lines_outside_the_block_are_removed(self, sc):
        text = (
            "camera_auto_detect=1\n"
            "dtoverlay=imx477,cam0\n"
            "dtparam=i2c_arm=on\n"
            "dtoverlay=vc4-kms-v3d\n"
            "[all]\n"
            "dtoverlay=disable-bt\n"
        )

        result = sc.config_txt(text)

        before_block = result.split("# BEGIN opencinematix")[0]
        assert before_block == "camera_auto_detect=1\ndtoverlay=vc4-kms-v3d\n[all]\n\n"
        for line in BLOCK.splitlines()[2:-1]:
            assert result.count(line + "\n") == 1

    def test_section_headers_outside_the_block_are_kept(self, sc):
        text = "[cm4]\notg_mode=1\n[all]\nauto_initramfs=1\n"

        assert sc.config_txt(text).startswith(text)

    def test_replaces_existing_block(self, sc):
        old = PI_CONFIG + "\n" + BEGIN + "\n[all]\ndtoverlay=old\n" + END + "\n"
        result = sc.config_txt(old)
        assert result == PI_CONFIG + "\n" + BLOCK
        assert "dtoverlay=old" not in result

    def test_block_in_the_middle_is_moved_to_end(self, sc):
        text = "a=1\n" + BEGIN + "\nx=2\n" + END + "\nb=3\n"
        result = sc.config_txt(text)
        assert result == "a=1\nb=3\n\n" + BLOCK

    def test_strips_trailing_blank_lines(self, sc):
        assert sc.config_txt(PI_CONFIG + "\n\n\n") == PI_CONFIG + "\n" + BLOCK

    def test_single_block_only(self, sc):
        result = sc.config_txt(sc.config_txt(PI_CONFIG))
        assert result.count(BEGIN) == 1
        assert result.count(END) == 1

    def test_ends_with_single_newline(self, sc):
        result = sc.config_txt(PI_CONFIG)
        assert result.endswith(END + "\n")
        assert not result.endswith("\n\n")

    def test_other_content_kept_in_order(self, sc):
        result = sc.config_txt(PI_CONFIG)
        assert result.index("[cm4]") < result.index("[all]\nenable_uart=1")
        assert result.startswith(PI_CONFIG)


    @pytest.mark.parametrize("text", [
        BEGIN + "\n[all]\ndtoverlay=old\n",
        "a=1\n" + BEGIN + "\n",
        PI_CONFIG + BEGIN + "\n" + BLOCK.splitlines()[1] + "\n",
    ])
    def test_begin_without_end_raises(self, sc, text):
        with pytest.raises(ValueError):
            sc.config_txt(text)


class TestCmdline:
    @pytest.mark.parametrize("text", [
        "",
        "\n",
        "   \n",
        "quiet splash loglevel=3\n",
        "rootfstype=ext4 rootwait\n",
    ])
    def test_missing_root_raises(self, sc, text):
        with pytest.raises(ValueError):
            sc.cmdline(text)

    def test_real_line(self, sc):
        result = sc.cmdline(REAL_CMDLINE)
        tokens = result.split()
        assert "loglevel=1" in tokens
        assert "loglevel=3" not in tokens
        assert tokens.count("console=ttyAMA0,115200") == 1
        assert tokens.count("console=tty1") == 1
        assert "video=HDMI-A-1:1920x1080@60" in tokens
        assert "fsck.repair=yes" in tokens
        assert "root=PARTUUID=35fbf819-02" in tokens

    def test_real_line_exact(self, sc):
        expected = (
            "coherent_pool=1M 8250.nr_uarts=1 snd_bcm2835.enable_headphones=0 "
            "cgroup_disable=memory console=ttyAMA0,115200 console=tty1 "
            "root=PARTUUID=35fbf819-02 rootfstype=ext4 fsck.repair=yes rootwait "
            "quiet splash loglevel=1 video=HDMI-A-1:1920x1080@60 "
            "isolcpus=managed_irq,domain,3 nohz_full=3 rcu_nocbs=3 "
            "irqaffinity=0-2 vt.global_cursor_default=0 logo.nologo\n"
        )
        assert sc.cmdline(REAL_CMDLINE) == expected

    def test_all_managed_present(self, sc):
        tokens = sc.cmdline(REAL_CMDLINE).split()
        for item in MANAGED:
            assert tokens.count(item) == 1

    def test_missing_managed_appended_in_order(self, sc):
        result = sc.cmdline("root=/dev/sda1\n")
        assert result == "root=/dev/sda1 " + " ".join(MANAGED) + "\n"

    def test_existing_value_replaced_in_place(self, sc):
        result = sc.cmdline("a=1 nohz_full=1,2 b=2 root=/dev/x\n")
        tokens = result.split()
        assert tokens[:3] == ["a=1", "nohz_full=3", "b=2"]
        assert "nohz_full=1,2" not in tokens

    def test_flag_kept_in_place(self, sc):
        tokens = sc.cmdline("a=1 quiet b=2 root=/dev/x\n").split()
        assert tokens[:3] == ["a=1", "quiet", "b=2"]
        assert tokens.count("quiet") == 1

    def test_duplicate_unmanaged_keys_kept(self, sc):
        text = "snd_bcm2835.enable_hdmi=1 x=1 snd_bcm2835.enable_hdmi=0 root=/dev/x\n"
        tokens = sc.cmdline(text).split()
        assert tokens[:3] == [
            "snd_bcm2835.enable_hdmi=1",
            "x=1",
            "snd_bcm2835.enable_hdmi=0",
        ]

    def test_video_and_fsck_mode_untouched(self, sc):
        text = "video=DSI-1:800x480 fsck.mode=skip root=/dev/x\n"
        tokens = sc.cmdline(text).split()
        assert tokens[:2] == ["video=DSI-1:800x480", "fsck.mode=skip"]

    def test_idempotent(self, sc):
        once = sc.cmdline(REAL_CMDLINE)
        assert sc.cmdline(once) == once

    def test_single_line_single_newline(self, sc):
        result = sc.cmdline("a=1 b=2 root=/dev/x  \n\n")
        assert result.endswith("\n")
        assert not result.endswith("\n\n")
        assert result.count("\n") == 1

    def test_no_trailing_newline_input(self, sc):
        result = sc.cmdline("a=1 root=/dev/x")
        assert result.startswith("a=1 ")
        assert result.endswith("\n")

    def test_multiple_whitespace_collapsed(self, sc):
        result = sc.cmdline("a=1   b=2\t c=3 root=/dev/x\n")
        assert result.split()[:3] == ["a=1", "b=2", "c=3"]
        assert "  " not in result


class TestFstab:
    def test_appends_line(self, sc):
        assert sc.fstab(FSTAB, "dev") == FSTAB + FSTAB_LINE

    def test_user_in_options(self, sc):
        assert "uid=pi,gid=pi," in sc.fstab(FSTAB, "pi")

    def test_replaces_existing_raw_line(self, sc):
        old = FSTAB + "UUID=1234-ABCD /media/RAW exfat defaults 0 0\n"
        result = sc.fstab(old, "dev")
        assert result == FSTAB + FSTAB_LINE
        assert "1234-ABCD" not in result

    def test_removes_every_raw_line(self, sc):
        old = (
            FSTAB
            + "UUID=1 /media/RAW exfat defaults 0 0\n"
            + "UUID=2\t/media/RAW\tvfat\tdefaults\t0\t0\n"
        )
        result = sc.fstab(old, "dev")
        assert result.count("/media/RAW") == 2
        assert result.count(FSTAB_LINE) == 1

    def test_replaces_raw_line_with_trailing_slash(self, sc):
        old = FSTAB + "UUID=1234-ABCD /media/RAW/ exfat defaults 0 0\n"
        result = sc.fstab(old, "dev")
        assert result == FSTAB + FSTAB_LINE
        assert "1234-ABCD" not in result

    def test_comment_lines_untouched(self, sc):
        result = sc.fstab("# LABEL=RAW /media/RAW exfat defaults 0 0\n", "dev")
        assert result.startswith("# LABEL=RAW /media/RAW exfat defaults 0 0\n")
        assert result.endswith(FSTAB_LINE)

    def test_other_mounts_untouched(self, sc):
        text = FSTAB + "UUID=9 /media/RAW2 exfat defaults 0 0\nUUID=8 /mnt/media/RAW ext4 defaults 0 0\n"
        result = sc.fstab(text, "dev")
        assert "/media/RAW2" in result
        assert "/mnt/media/RAW" in result

    def test_idempotent(self, sc):
        once = sc.fstab(FSTAB, "dev")
        assert sc.fstab(once, "dev") == once

    def test_empty_text(self, sc):
        assert sc.fstab("", "dev") == FSTAB_LINE

    def test_missing_trailing_newline(self, sc):
        result = sc.fstab("proc /proc proc defaults 0 0", "dev")
        assert result == "proc /proc proc defaults 0 0\n" + FSTAB_LINE

    def test_ends_with_newline(self, sc):
        assert sc.fstab(FSTAB, "dev").endswith("\n")


class TestWriteIfChanged:
    NOW = datetime(2026, 12, 16, 9, 8, 7)

    def test_unchanged_returns_none(self, sc, tmp_path):
        path = tmp_path / "f.txt"
        path.write_text("same\n")
        assert sc.write_if_changed(path, "same\n", now = self.NOW) is None

    def test_unchanged_no_backup_and_mtime_kept(self, sc, tmp_path):
        path = tmp_path / "f.txt"
        path.write_text("same\n")
        os.utime(path, (1000, 1000))
        sc.write_if_changed(path, "same\n", now = self.NOW)
        assert path.stat().st_mtime == 1000
        assert list(tmp_path.iterdir()) == [path]

    def test_changed_creates_backup(self, sc, tmp_path):
        path = tmp_path / "f.txt"
        path.write_text("old\n")
        backup = sc.write_if_changed(path, "new\n", now = self.NOW)
        assert backup == tmp_path / "f.txt.bak-20261216-090807"
        assert backup.read_text() == "old\n"
        assert path.read_text() == "new\n"

    def test_backup_next_to_file_as_path(self, sc, tmp_path):
        path = tmp_path / "f.txt"
        path.write_text("old\n")
        backup = sc.write_if_changed(path, "new\n", now = self.NOW)
        assert isinstance(backup, Path)
        assert backup.parent == path.parent

    def test_default_now(self, sc, tmp_path):
        path = tmp_path / "f.txt"
        path.write_text("old\n")
        backup = sc.write_if_changed(path, "new\n")
        assert backup.name.startswith("f.txt.bak-")
        stamp = backup.name[len("f.txt.bak-"):]
        datetime.strptime(stamp, "%Y%m%d-%H%M%S")

    def test_missing_file_written_without_backup(self, sc, tmp_path):
        path = tmp_path / "new.txt"
        assert sc.write_if_changed(path, "hello\n", now = self.NOW) is None
        assert path.read_text() == "hello\n"
        assert list(tmp_path.iterdir()) == [path]

    def test_accepts_str_path(self, sc, tmp_path):
        path = tmp_path / "f.txt"
        path.write_text("old\n")
        backup = sc.write_if_changed(str(path), "new\n", now = self.NOW)
        assert Path(backup).read_text() == "old\n"
        assert path.read_text() == "new\n"


    def test_preserves_file_mode(self, sc, tmp_path):
        path = tmp_path / "f.txt"
        path.write_text("old\n")
        path.chmod(0o640)
        sc.write_if_changed(path, "new\n", now = self.NOW)
        assert path.read_text() == "new\n"
        assert path.stat().st_mode & 0o777 == 0o640

    def test_replace_failure_leaves_original_untouched(self, sc, tmp_path, monkeypatch):
        path = tmp_path / "f.txt"
        path.write_text("old\n")

        def failing_replace(source, target):
            raise OSError("replace failed")

        monkeypatch.setattr(os, "replace", failing_replace)
        with pytest.raises(OSError):
            sc.write_if_changed(path, "new\n", now = self.NOW)
        assert path.read_text() == "old\n"
        leftovers = [p for p in tmp_path.iterdir() if p != path and ".bak-" not in p.name]
        assert leftovers == []

    def test_replace_failure_on_missing_file_leaves_nothing(self, sc, tmp_path, monkeypatch):
        path = tmp_path / "new.txt"

        def failing_replace(source, target):
            raise OSError("replace failed")

        monkeypatch.setattr(os, "replace", failing_replace)
        with pytest.raises(OSError):
            sc.write_if_changed(path, "hello\n", now = self.NOW)
        assert list(tmp_path.iterdir()) == []

    def test_content_is_fsynced(self, sc, tmp_path, monkeypatch):
        path = tmp_path / "f.txt"
        path.write_text("old\n")
        synced = []
        real_fsync = os.fsync
        monkeypatch.setattr(os, "fsync", lambda fd: (synced.append(fd), real_fsync(fd))[1])
        sc.write_if_changed(path, "new\n", now = self.NOW)
        assert synced

    def test_replaces_via_os_replace_from_same_directory(self, sc, tmp_path, monkeypatch):
        path = tmp_path / "f.txt"
        path.write_text("old\n")
        seen = []
        real_replace = os.replace

        def recording_replace(source, target):
            seen.append((Path(source), Path(target)))
            real_replace(source, target)

        monkeypatch.setattr(os, "replace", recording_replace)
        sc.write_if_changed(path, "new\n", now = self.NOW)
        assert len(seen) == 1
        source, target = seen[0]
        assert target == path
        assert source.parent == path.parent
        assert source != path
        assert path.read_text() == "new\n"

    def test_no_temp_file_left_after_success(self, sc, tmp_path):
        path = tmp_path / "f.txt"
        path.write_text("old\n")
        backup = sc.write_if_changed(path, "new\n", now = self.NOW)
        assert sorted(p.name for p in tmp_path.iterdir()) == sorted([path.name, backup.name])


class TestMain:
    def test_cmdline_without_root_is_error(self, sc, tmp_path, capsys):
        path = tmp_path / "cmdline.txt"
        path.write_text("quiet splash\n")
        assert sc.main(["cmdline", str(path)]) == 1
        captured = capsys.readouterr()
        assert captured.err != ""
        assert captured.out == ""
        assert path.read_text() == "quiet splash\n"
        assert list(tmp_path.iterdir()) == [path]

    def test_cmdline_empty_file_is_error(self, sc, tmp_path, capsys):
        path = tmp_path / "cmdline.txt"
        path.write_text("")
        assert sc.main(["cmdline", str(path)]) == 1
        assert capsys.readouterr().err != ""
        assert path.read_text() == ""
        assert list(tmp_path.iterdir()) == [path]

    def test_config_txt_unterminated_block_is_error(self, sc, tmp_path, capsys):
        path = tmp_path / "config.txt"
        text = PI_CONFIG + BEGIN + "\n[all]\ndtoverlay=old\n"
        path.write_text(text)
        assert sc.main(["config-txt", str(path)]) == 1
        captured = capsys.readouterr()
        assert captured.err != ""
        assert captured.out == ""
        assert path.read_text() == text
        assert list(tmp_path.iterdir()) == [path]

    def test_config_txt_changed(self, sc, tmp_path, capsys):
        path = tmp_path / "config.txt"
        path.write_text(PI_CONFIG)
        assert sc.main(["config-txt", str(path)]) == 0
        out = capsys.readouterr().out
        assert out.startswith(f"changed {path}, backup ")
        assert "bak-" in out
        assert path.read_text() == PI_CONFIG + "\n" + BLOCK
        backups = [p for p in tmp_path.iterdir() if ".bak-" in p.name]
        assert len(backups) == 1
        assert backups[0].read_text() == PI_CONFIG
        assert str(backups[0]) in out

    def test_config_txt_unchanged(self, sc, tmp_path, capsys):
        path = tmp_path / "config.txt"
        path.write_text(sc.config_txt(PI_CONFIG))
        assert sc.main(["config-txt", str(path)]) == 0
        assert capsys.readouterr().out == f"unchanged {path}\n"
        assert len(list(tmp_path.iterdir())) == 1

    def test_cmdline_changed(self, sc, tmp_path, capsys):
        path = tmp_path / "cmdline.txt"
        path.write_text(REAL_CMDLINE)
        assert sc.main(["cmdline", str(path)]) == 0
        assert capsys.readouterr().out.startswith(f"changed {path}, backup ")
        assert path.read_text() == sc.cmdline(REAL_CMDLINE)

    def test_cmdline_unchanged_second_run(self, sc, tmp_path, capsys):
        path = tmp_path / "cmdline.txt"
        path.write_text(REAL_CMDLINE)
        sc.main(["cmdline", str(path)])
        capsys.readouterr()
        assert sc.main(["cmdline", str(path)]) == 0
        assert capsys.readouterr().out == f"unchanged {path}\n"

    def test_fstab_changed(self, sc, tmp_path, capsys):
        path = tmp_path / "fstab"
        path.write_text(FSTAB)
        assert sc.main(["fstab", str(path), "--user", "dev"]) == 0
        assert capsys.readouterr().out.startswith(f"changed {path}, backup ")
        assert path.read_text() == FSTAB + FSTAB_LINE

    def test_fstab_unchanged(self, sc, tmp_path, capsys):
        path = tmp_path / "fstab"
        path.write_text(FSTAB + FSTAB_LINE)
        assert sc.main(["fstab", str(path), "--user", "dev"]) == 0
        assert capsys.readouterr().out == f"unchanged {path}\n"

    def test_fstab_user_before_path(self, sc, tmp_path):
        path = tmp_path / "fstab"
        path.write_text(FSTAB)
        assert sc.main(["fstab", "--user", "dev", str(path)]) == 0
        assert path.read_text() == FSTAB + FSTAB_LINE

    def test_fstab_without_user(self, sc, tmp_path, capsys):
        path = tmp_path / "fstab"
        path.write_text(FSTAB)
        assert sc.main(["fstab", str(path)]) == 2
        assert capsys.readouterr().err != ""
        assert path.read_text() == FSTAB

    @pytest.mark.parametrize("command", ["config-txt", "cmdline"])
    def test_missing_file_is_error(self, sc, tmp_path, capsys, command):
        path = tmp_path / "missing.txt"
        assert sc.main([command, str(path)]) == 1
        captured = capsys.readouterr()
        assert captured.err != ""
        assert captured.out == ""
        assert not path.exists()

    def test_unknown_command(self, sc, capsys):
        assert sc.main(["bogus", "x"]) == 2
        assert capsys.readouterr().err != ""

    def test_no_args(self, sc, capsys):
        assert sc.main([]) == 2
        assert capsys.readouterr().err != ""

    @pytest.mark.parametrize("command", ["config-txt", "cmdline", "fstab"])
    def test_missing_path_argument(self, sc, capsys, command):
        assert sc.main([command]) == 2
        assert capsys.readouterr().err != ""


class TestCli:
    def test_no_args_exits_2(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT)], capture_output = True, text = True
        )
        assert result.returncode == 2
        assert "usage" in result.stderr.lower()

    def test_runs_on_file(self, tmp_path):
        path = tmp_path / "cmdline.txt"
        path.write_text("root=/dev/sda1\n")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "cmdline", str(path)],
            capture_output = True,
            text = True,
        )
        assert result.returncode == 0
        assert result.stdout.startswith(f"changed {path}, backup ")
        assert "loglevel=1" in path.read_text()
