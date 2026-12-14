from luma.core.interface.serial import i2c
from luma.oled.device import sh1106
from PIL import Image, ImageDraw

from core.hal.capabilities import TextSurface


LINE_HEIGHT = 12


class OledDisplay(TextSurface):
    def __init__(self, address = 0x3c, port = 1, line_height = LINE_HEIGHT, rotate = 0):
        # luma's sh1106 uses the rotated width as row stride, so rotate here instead
        self.device = sh1106(i2c(port = port, address = address))
        self.line_height = line_height
        self.rotate = rotate % 4

    @property
    def _size(self):
        if self.rotate % 2:
            return (self.device.height, self.device.width)
        return (self.device.width, self.device.height)

    @property
    def capacity(self):
        return self._size[1] // self.line_height

    def show(self, lines):
        image = Image.new("1", self._size)
        draw = ImageDraw.Draw(image)
        for index, line in enumerate(lines[:self.capacity]):
            draw.text((0, index * self.line_height), str(line), fill = 255)
        self.device.display(image.rotate(-90 * self.rotate, expand = True))

    def clear(self):
        self.device.clear()

    def close(self):
        self.device.cleanup()
