#!/usr/bin/env python3
import argparse
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

BEGIN = "# BEGIN opencinematix"
END = "# END opencinematix"

CONFIG_LINES = [
    "[all]",
    "dtparam=i2c_arm=on",
    "dtparam=i2c_arm_baudrate=400000",
    "dtoverlay=imx477,cam0",
    "dtoverlay=disable-bt",
    "disable_splash=1",
    "avoid_warnings=1",
    "hdmi_ignore_cec_init=1",
]
CONFIG_BLOCK = "\n".join([BEGIN, *CONFIG_LINES, END]) + "\n"

CMDLINE_PARAMS = [
    "isolcpus=managed_irq,domain,3",
    "nohz_full=3",
    "rcu_nocbs=3",
    "irqaffinity=0-2",
    "vt.global_cursor_default=0",
    "logo.nologo",
    "quiet",
    "loglevel=1",
]

RAW_MOUNT = "/media/RAW"


def config_txt(text):
    kept = []
    inside = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == BEGIN:
            inside = True
        elif inside:
            if stripped == END:
                inside = False
        elif stripped not in CONFIG_LINES[1:]:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    body = "".join(line + "\n" for line in kept)
    if text == "" or text.endswith("\n"):
        body += "\n"
    if inside:
        raise ValueError(f"'{BEGIN}' without '{END}'")
    return body + CONFIG_BLOCK


def cmdline(text):
    managed = {item.split("=", 1)[0]: item for item in CMDLINE_PARAMS}
    tokens = text.split()
    if not any(token.startswith("root=") for token in tokens):
        raise ValueError("no root= parameter in cmdline")
    result = []
    seen = set()
    for token in tokens:
        key = token.split("=", 1)[0]
        if key not in managed:
            result.append(token)
        elif key not in seen:
            seen.add(key)
            result.append(managed[key])
    for key, item in managed.items():
        if key not in seen:
            result.append(item)
    return " ".join(result) + "\n"


def fstab(text, user):
    kept = []
    for line in text.splitlines():
        fields = line.split()
        if fields and not fields[0].startswith("#") and len(fields) > 1 and fields[1].rstrip("/") == RAW_MOUNT:
            continue
        kept.append(line)
    entry = (
        f"LABEL=RAW  {RAW_MOUNT}  exfat  "
        f"uid={user},gid={user},nofail,x-systemd.device-timeout=5  0  0"
    )
    return "".join(line + "\n" for line in kept) + entry + "\n"


def write_if_changed(path, content, now = None):
    path = Path(path)
    backup = None
    if path.exists():
        if path.read_text() == content:
            return None
        stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
        backup = path.with_name(f"{path.name}.bak-{stamp}")
        shutil.copy2(path, backup)
    handle, name = tempfile.mkstemp(dir = path.parent, prefix = "." + path.name + ".")
    temp = Path(name)
    try:
        with os.fdopen(handle, "w") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if path.exists():
            shutil.copymode(path, temp)
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok = True)
        raise
    return backup


def build_parser():
    parser = argparse.ArgumentParser(prog = "system_config.py")
    commands = parser.add_subparsers(dest = "command", required = True)
    commands.add_parser("config-txt").add_argument("path")
    commands.add_parser("cmdline").add_argument("path")
    fstab_parser = commands.add_parser("fstab")
    fstab_parser.add_argument("path")
    fstab_parser.add_argument("--user", required = True)
    return parser


def main(argv):
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exit:
        return exit.code if isinstance(exit.code, int) else 2
    path = Path(args.path)
    try:
        text = path.read_text()
    except OSError as error:
        print(f"error: {error}", file = sys.stderr)
        return 1
    try:
        if args.command == "config-txt":
            new = config_txt(text)
        elif args.command == "cmdline":
            new = cmdline(text)
        else:
            new = fstab(text, args.user)
    except ValueError as error:
        print(f"error: {error}", file = sys.stderr)
        return 1
    try:
        changed = new != text
        backup = write_if_changed(path, new)
    except OSError as error:
        print(f"error: {error}", file = sys.stderr)
        return 1
    if not changed:
        print(f"unchanged {args.path}")
    else:
        print(f"changed {args.path}, backup {backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
