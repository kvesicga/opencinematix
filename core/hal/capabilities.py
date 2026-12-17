from abc import ABC, abstractmethod


class DiscreteTrigger(ABC):
    """Fires an event. A push button."""

    @abstractmethod
    def on_trigger(self, callback):
        ...


class RelativeDelta(ABC):
    """Reports signed increments. A rotary encoder."""

    @abstractmethod
    def on_delta(self, callback):
        ...


class TextSurface(ABC):
    """Renders lines of text. A small display.

    selected is one row index, None, or a collection of row indexes. Every
    listed row is highlighted. None highlights nothing.
    """

    @abstractmethod
    def show(self, lines, selected = None):
        ...


class TwoState(ABC):
    """On/off with position. A toggle switch or a held button.

    The callback gets True when the control closes and False when it opens.
    """

    @abstractmethod
    def on_state(self, callback):
        ...


class ImageSurface(ABC):
    """Shows a picture. A framebuffer."""

    @property
    @abstractmethod
    def size(self):
        ...

    @abstractmethod
    def show(self, image):
        ...

    @abstractmethod
    def clear(self):
        ...
