import lgpio

from core.hal.capabilities import RelativeDelta
from core.hal.quadrature import QuadratureDecoder

GPIO_CHIP = 0


class RotaryEncoder(RelativeDelta):
    def __init__(self, pin_a, pin_b):
        self.decoder = QuadratureDecoder()
        self.callback = None

        self.pin_a = pin_a
        self.pin_b = pin_b
        self.state = {pin_a: 1, pin_b: 1}

        self.handle = lgpio.gpiochip_open(GPIO_CHIP)
        lgpio.gpio_claim_alert(self.handle, pin_a, lgpio.BOTH_EDGES, lgpio.SET_PULL_UP)
        lgpio.gpio_claim_alert(self.handle, pin_b, lgpio.BOTH_EDGES, lgpio.SET_PULL_UP)

        self.callback_a = lgpio.callback(self.handle, pin_a, lgpio.BOTH_EDGES, self._on_edge)
        self.callback_b = lgpio.callback(self.handle, pin_b, lgpio.BOTH_EDGES, self._on_edge)

    def _on_edge(self, chip, gpio, level, tick):
        if level not in (0, 1):
            return

        self.state[gpio] = level
        step = self.decoder.update(self.state[self.pin_a], self.state[self.pin_b])

        if step and self.callback:
            self.callback(step)

    def on_delta(self, callback):
        self.callback = callback

    def close(self):
        self.callback_a.cancel()
        self.callback_b.cancel()
        lgpio.gpiochip_close(self.handle)
