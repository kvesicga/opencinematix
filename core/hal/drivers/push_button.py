from gpiozero import Button

from core.hal.capabilities import DiscreteTrigger, TwoState


class PushButton(DiscreteTrigger, TwoState):
    def __init__(self, pin, debounce_ms = 50):
        self.p = Button(pin, pull_up = True, bounce_time = debounce_ms / 1000)
        self.trigger_callback = None
        self.state_callback = None

        self.p.when_pressed = self._handle_press
        self.p.when_released = self._handle_release

    def _handle_press(self):
        if self.trigger_callback:
            self.trigger_callback()
        if self.state_callback:
            self.state_callback(True)

    def _handle_release(self):
        if self.state_callback:
            self.state_callback(False)

    def on_trigger(self, callback):
        self.trigger_callback = callback

    def on_state(self, callback):
        self.state_callback = callback

    def close(self):
        if self.p.closed:
            return
        self.p.when_pressed = None
        self.p.when_released = None
        self.p.close()
