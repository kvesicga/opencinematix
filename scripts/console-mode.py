#!/usr/bin/env python3
import fcntl
import os
import sys

KDSETMODE = 0x4B3A
KD_TEXT = 0
KD_GRAPHICS = 1

MODES = {"text": KD_TEXT, "graphics": KD_GRAPHICS}
USAGE = "usage: console-mode.py text|graphics [tty]"


def set_mode(mode, tty = "/dev/tty1"):
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    value = MODES[mode]
    fd = os.open(tty, os.O_RDWR | os.O_NOCTTY)
    try:
        fcntl.ioctl(fd, KDSETMODE, value)
    finally:
        os.close(fd)


def main(argv):
    if len(argv) not in (1, 2) or argv[0] not in MODES:
        print(USAGE, file = sys.stderr)
        return 2
    try:
        set_mode(*argv)
    except OSError as error:
        print(f"console-mode: {error}", file = sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
