import pytest
from gpiozero import Device
from gpiozero.pins.mock import MockFactory

from core.hal.capabilities import DiscreteTrigger, TwoState
from core.hal.drivers.push_button import PushButton

PIN = 22


@pytest.fixture(autouse = True)
def mock_pins():
    previous = Device.pin_factory
    Device.pin_factory = MockFactory()
    yield Device.pin_factory
    Device.pin_factory = previous


@pytest.fixture
def make_button(mock_pins):
    created = []

    def make(debounce_ms = 0, **kwargs):
        button = PushButton(PIN, debounce_ms = debounce_ms, **kwargs)
        created.append(button)
        return button, mock_pins.pin(PIN)

    yield make

    for button in created:
        try:
            button.close()
        except Exception:
            pass


def test_implements_both_capabilities(make_button):
    button, _ = make_button()

    assert isinstance(button, DiscreteTrigger)
    assert isinstance(button, TwoState)


def test_press_fires_trigger(make_button):
    button, pin = make_button()
    calls = []
    button.on_trigger(lambda: calls.append("trigger"))

    pin.drive_low()

    assert calls == ["trigger"]


def test_release_does_not_fire_trigger(make_button):
    button, pin = make_button()
    calls = []
    pin.drive_low()
    button.on_trigger(lambda: calls.append("trigger"))

    pin.drive_high()

    assert calls == []


def test_press_reports_true_state(make_button):
    button, pin = make_button()
    states = []
    button.on_state(states.append)

    pin.drive_low()

    assert states == [True]


def test_release_reports_false_state(make_button):
    button, pin = make_button()
    states = []
    button.on_state(states.append)

    pin.drive_low()
    pin.drive_high()

    assert states == [True, False]


def test_second_press_after_release_reports_again(make_button):
    button, pin = make_button()
    states = []
    button.on_state(states.append)

    for _ in range(2):
        pin.drive_low()
        pin.drive_high()

    assert states == [True, False, True, False]


def test_trigger_and_state_callbacks_are_independent(make_button):
    button, pin = make_button()
    triggers = []
    states = []
    button.on_trigger(lambda: triggers.append(1))
    button.on_state(states.append)

    pin.drive_low()
    pin.drive_high()

    assert triggers == [1]
    assert states == [True, False]


def test_no_callbacks_registered_does_not_raise(make_button):
    _, pin = make_button()

    pin.drive_low()
    pin.drive_high()


def test_only_state_callback_registered_does_not_raise(make_button):
    button, pin = make_button()
    button.on_state(lambda state: None)

    pin.drive_low()
    pin.drive_high()


def test_only_trigger_callback_registered_does_not_raise(make_button):
    button, pin = make_button()
    button.on_trigger(lambda: None)

    pin.drive_low()
    pin.drive_high()


def test_default_debounce_is_50_ms(mock_pins):
    button = PushButton(PIN)

    assert mock_pins.pin(PIN).bounce == pytest.approx(0.05)
    button.close()


def test_debounce_ms_is_converted_to_seconds(mock_pins):
    button = PushButton(PIN, debounce_ms = 120)

    assert mock_pins.pin(PIN).bounce == pytest.approx(0.12)
    button.close()


def test_uses_pull_up(make_button):
    _, pin = make_button()

    assert pin.pull == "up"


def test_close_detaches_handlers_and_closes_the_button(make_button):
    button, _ = make_button()

    button.close()

    assert button.p.when_pressed is None
    assert button.p.when_released is None
    assert button.p.closed


def test_second_close_emits_no_warning(make_button, recwarn):
    button, _ = make_button()
    button.close()

    button.close()

    assert [w for w in recwarn if "CallbackSetToNone" in type(w.message).__name__] == []


def test_no_events_after_close(make_button):
    button, pin = make_button()
    calls = []
    button.on_trigger(lambda: calls.append("trigger"))
    button.on_state(calls.append)

    button.close()

    assert calls == []
