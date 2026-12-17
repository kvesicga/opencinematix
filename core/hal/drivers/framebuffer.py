import fcntl
import logging
import os

import numpy as np
from PIL import Image

from core.hal.capabilities import ImageSurface

logger = logging.getLogger(__name__)

KDSETMODE = 0x4B3A
KD_TEXT = 0
KD_GRAPHICS = 1


class Framebuffer(ImageSurface):
    def __init__(self, device = "/dev/fb0", sysfs = "/sys/class/graphics/fb0", console = None):
        self._device = device
        self._console_fd = None
        width, height = self._read(sysfs, "virtual_size").split(",")
        self._size = (int(width), int(height))
        self._bpp = int(self._read(sysfs, "bits_per_pixel"))
        if self._bpp not in (16, 32):
            raise ValueError(f"unsupported bits per pixel: {self._bpp}")
        self._stride = int(self._read(sysfs, "stride"))
        if console is not None:
            self._enter_graphics(console)

    def _enter_graphics(self, console):
        fd = None
        try:
            fd = os.open(console, os.O_WRONLY | os.O_NOCTTY)
            fcntl.ioctl(fd, KDSETMODE, KD_GRAPHICS)
        except OSError as error:
            logger.warning("console %s not switched to graphics mode: %s", console, error)
            if fd is not None:
                os.close(fd)
            return
        self._console_fd = fd

    @staticmethod
    def _read(sysfs, name):
        with open(os.path.join(sysfs, name)) as handle:
            return handle.read().strip()

    @property
    def size(self):
        return self._size

    def show(self, image):
        width, height = self._size
        source = image if image.mode == "RGB" else image.convert("RGB")
        scale = min(width / source.width, height / source.height)
        fitted = source.resize(
            (max(1, round(source.width * scale)), max(1, round(source.height * scale))),
            Image.BILINEAR,
            reducing_gap = 2.0,
        )
        canvas = Image.new("RGB", self._size)
        canvas.paste(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
        rgb = np.asarray(canvas)
        if self._bpp == 16:
            r = rgb[..., 0].astype("<u2")
            g = rgb[..., 1].astype("<u2")
            b = rgb[..., 2].astype("<u2")
            packed = ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
            pixels = packed.astype("<u2").view(np.uint8).reshape(height, width * 2)
        else:
            pixels = np.zeros((height, width, 4), dtype = np.uint8)
            pixels[..., 0] = rgb[..., 2]
            pixels[..., 1] = rgb[..., 1]
            pixels[..., 2] = rgb[..., 0]
            pixels = pixels.reshape(height, width * 4)
        data = np.zeros((height, self._stride), dtype = np.uint8)
        data[:, :pixels.shape[1]] = pixels
        self._write(data.tobytes())

    def clear(self):
        self._write(bytes(self._stride * self._size[1]))

    def close(self):
        fd, self._console_fd = self._console_fd, None
        if fd is None:
            return
        try:
            fcntl.ioctl(fd, KDSETMODE, KD_TEXT)
        except OSError as error:
            logger.warning("console not restored to text mode: %s", error)
        try:
            os.close(fd)
        except OSError as error:
            logger.warning("closing console failed: %s", error)

    def _write(self, data):
        with open(self._device, "r+b") as handle:
            handle.write(data)
