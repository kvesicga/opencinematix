from luma.core.interface.serial import i2c
from luma.core.legacy import text
from luma.core.legacy.font import TINY_FONT
from luma.oled.device import sh1106
from PIL import Image, ImageDraw

from core.hal.capabilities import TextSurface


LINE_HEIGHT = 9
TOP_MARGIN = 2


class OledDisplay(TextSurface):
    def __init__(self, address = 0x3c, port = 1, rotate = 0):
        # luma's sh1106 uses the rotated width as row stride, so rotate here instead
        self.device = sh1106(i2c(port = port, address = address))
        self.rotate = rotate % 4

    @property
    def _size(self):
        if self.rotate % 2:
            return (self.device.height, self.device.width)
        return (self.device.width, self.device.height)

    @property
    def capacity(self):
        return (self._size[1] - TOP_MARGIN) // LINE_HEIGHT

    def show(self, lines, selected = None):
        if selected is None:
            selected = set()
        elif isinstance(selected, int):
            selected = {selected}
        else:
            selected = set(selected)
        width, height = self._size
        image = Image.new("1", (width, height))
        draw = ImageDraw.Draw(image)
        for row, line in enumerate(lines[:self.capacity]):
            y = TOP_MARGIN + row * LINE_HEIGHT
            highlighted = row in selected
            if highlighted:
                draw.rectangle((0, y, width - 1, y + LINE_HEIGHT - 1), fill = 1)
            text(draw, (1, y + 2), str(line).upper(), fill = 0 if highlighted else 1, font = TINY_FONT)
        self.device.display(image.rotate(-90 * self.rotate, expand = True))

    def clear(self):
        self.device.clear()

    def close(self):
        self.device.cleanup()
