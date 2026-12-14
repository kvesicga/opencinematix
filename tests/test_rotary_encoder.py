import importlib
import sys
import types

import pytest

from core.hal.quadrature import REST

PIN_A = 5
PIN_B = 6
MS = 1_000_000


class FakeCallback:
    def __init__(self, calls, handle, gpio, edges, func):
        self.calls = calls
        self.handle = handle
        self.gpio = gpio
        self.edges = edges
        self.func = func
        self.cancelled = False

    def cancel(self):
        self.cancelled = True
        self.calls.append(("cancel", self.gpio))


class FakeLgpio(types.ModuleType):
    BOTH_EDGES = 3
    SET_PULL_UP = 32

    def __init__(self):
        super().__init__("lgpio")
        self.calls = []
        self.levels = {}
        self.callbacks = []

    def gpiochip_open(self, chip):
        self.calls.append(("open", chip))
        return 42

    def gpiochip_close(self, handle):
        self.calls.append(("close", handle))

    def gpio_claim_alert(self, handle, gpio, edges, flags):
        self.calls.append(("claim_alert", handle, gpio, edges, flags))

    def gpio_read(self, handle, gpio):
        return self.levels.get(gpio, 1)

    def callback(self, handle, gpio, edges, func):
        cb = FakeCallback(self.calls, handle, gpio, edges, func)
        self.callbacks.append(cb)
        return cb

    def fire(self, gpio, level, tick):
        for cb in self.callbacks:
            if cb.gpio == gpio and not cb.cancelled:
                cb.func(0, gpio, level, tick)


@pytest.fixture
def lgpio(monkeypatch):
    fake = FakeLgpio()
    monkeypatch.setitem(sys.modules, "lgpio", fake)
    monkeypatch.delitem(sys.modules, "core.hal.drivers.rotary_encoder", raising=False)
    return fake


@pytest.fixture
def make_encoder(lgpio):
    module = importlib.import_module("core.hal.drivers.rotary_encoder")
    created = []

    def make(initial=REST, **kwargs):
        lgpio.levels = {PIN_A: initial[0], PIN_B: initial[1]}
        encoder = module.RotaryEncoder(PIN_A, PIN_B, **kwargs)
        steps = []
        encoder.on_delta(steps.append)
        created.append(encoder)
        return encoder, steps

    return make


def play(lgpio, edges):
    for pin, level, ms in edges:
        lgpio.fire(pin, level, int(ms * MS))


CW = [(PIN_B, 0, 10), (PIN_A, 1, 14), (PIN_B, 1, 18), (PIN_A, 0, 22)]
CCW = [(PIN_A, 1, 10), (PIN_B, 0, 14), (PIN_A, 0, 18), (PIN_B, 1, 22)]


def ambiguous(last_gap_ms):
    t = 100
    return [
        (PIN_B, 0, t),
        (PIN_A, 1, t + 4),
        (PIN_A, 0, t + 8),
        (PIN_B, 1, t + 8 + last_gap_ms),
    ]


def test_clockwise_detent_delivers_plus_one(lgpio, make_encoder):
    _, steps = make_encoder()

    play(lgpio, CW)

    assert steps == [1]


def test_counter_clockwise_detent_delivers_minus_one(lgpio, make_encoder):
    _, steps = make_encoder()

    play(lgpio, CCW)

    assert steps == [-1]


def test_two_clockwise_detents_deliver_two_steps(lgpio, make_encoder):
    _, steps = make_encoder()

    play(lgpio, CW)
    play(lgpio, [(pin, level, ms + 100) for pin, level, ms in CW])

    assert steps == [1, 1]


def test_ambiguous_sequence_with_short_final_gap_is_clockwise(lgpio, make_encoder):
    _, steps = make_encoder()

    play(lgpio, ambiguous(0.5))

    assert steps == [1]


def test_ambiguous_sequence_with_long_final_gap_is_counter_clockwise(lgpio, make_encoder):
    _, steps = make_encoder()

    play(lgpio, ambiguous(15))

    assert steps == [-1]


def test_watchdog_level_is_ignored(lgpio, make_encoder):
    _, steps = make_encoder()

    lgpio.fire(PIN_A, 2, 5 * MS)
    lgpio.fire(PIN_B, 2, 6 * MS)
    play(lgpio, CW)

    assert steps == [1]


def test_watchdog_level_in_the_middle_of_a_detent_is_ignored(lgpio, make_encoder):
    _, steps = make_encoder()

    play(lgpio, CW[:2])
    lgpio.fire(PIN_A, 2, 15 * MS)
    play(lgpio, CW[2:])

    assert steps == [1]


def test_start_away_from_rest_gives_no_spurious_step(lgpio, make_encoder):
    _, steps = make_encoder(initial=(1, 1))

    play(lgpio, [(PIN_A, 0, 10)])

    assert steps == []


def test_detent_after_start_away_from_rest_still_counts(lgpio, make_encoder):
    _, steps = make_encoder(initial=(1, 1))

    play(lgpio, [(PIN_A, 0, 10)])
    play(lgpio, [(pin, level, ms + 100) for pin, level, ms in CW])

    assert steps == [1]


def test_custom_rest_is_passed_through(lgpio, make_encoder):
    _, steps = make_encoder(initial=(1, 1), rest=(1, 1))

    play(lgpio, [(PIN_A, 0, 10), (PIN_B, 0, 14), (PIN_A, 1, 18), (PIN_B, 1, 22)])

    assert steps == [1]


def test_no_callback_registered_does_not_raise(lgpio, make_encoder):
    encoder, _ = make_encoder()
    encoder.callback = None

    play(lgpio, CW)


def test_claims_both_pins_with_pull_up_and_both_edges(lgpio, make_encoder):
    make_encoder()

    claims = [c for c in lgpio.calls if c[0] == "claim_alert"]

    assert sorted(c[2] for c in claims) == [PIN_A, PIN_B]
    assert all(c[3] == lgpio.BOTH_EDGES for c in claims)
    assert all(c[4] == lgpio.SET_PULL_UP for c in claims)


def test_never_sets_a_debounce_filter(lgpio, make_encoder):
    make_encoder()

    assert not hasattr(lgpio, "gpio_set_debounce_micros")
    assert all(c[0] in ("open", "claim_alert") for c in lgpio.calls)


def test_registers_edge_callbacks_on_both_pins(lgpio, make_encoder):
    make_encoder()

    assert sorted(cb.gpio for cb in lgpio.callbacks) == [PIN_A, PIN_B]
    assert all(cb.edges == lgpio.BOTH_EDGES for cb in lgpio.callbacks)


def test_close_cancels_callbacks_before_closing_chip(lgpio, make_encoder):
    encoder, _ = make_encoder()

    encoder.close()

    names = [c[0] for c in lgpio.calls]
    assert names.count("cancel") == 2
    assert names[-1] == "close"
    assert all(cb.cancelled for cb in lgpio.callbacks)
    assert ("close", 42) in lgpio.calls
