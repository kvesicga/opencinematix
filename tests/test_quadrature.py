import re
from pathlib import Path

import pytest

from core.hal.quadrature import (
    GLITCH_NS,
    MAX_EXCURSION,
    REST,
    SNAP_NS,
    QuadratureDecoder,
)

DATA_DIR = Path(__file__).parent / "data"
EVENT = re.compile(r"^\s*([\d.]+)\s+ms\s+(\w+)\s+->\s+\d+\s+AB=([01])([01])\s*$")

CW_STATES = [(0, 0), (1, 0), (1, 1), (0, 1)]
CCW_STATES = [(1, 1), (1, 0), (0, 0), (0, 1)]


def ns(ms):
    return round(ms * 1_000_000)


def feed(decoder, events):
    return [decoder.update(a, b, ns(ms)) for a, b, ms in events]


def timed(states, start_ms=0.0, gap_ms=10.0):
    return [(a, b, start_ms + i * gap_ms) for i, (a, b) in enumerate(states)]


def cw(start_ms=0.0):
    return timed(CW_STATES, start_ms)


def ccw(start_ms=0.0):
    return timed(CCW_STATES, start_ms)


def ambiguous(final_gap_ms, start_ms=0.0):
    return [
        (0, 0, start_ms),
        (1, 0, start_ms + 10),
        (0, 0, start_ms + 20),
        (0, 1, start_ms + 20 + final_gap_ms),
    ]


def test_constants():
    assert REST == (0, 1)
    assert GLITCH_NS == 2_000_000
    assert SNAP_NS == 5_000_000
    assert MAX_EXCURSION == 12


def test_clean_clockwise_reports_step_on_return_to_rest():
    assert feed(QuadratureDecoder(), cw()) == [0, 0, 0, 1]


def test_clean_counter_clockwise_reports_step_on_return_to_rest():
    assert feed(QuadratureDecoder(), ccw()) == [0, 0, 0, -1]


def test_several_detents_in_a_row():
    decoder = QuadratureDecoder()
    events = cw(0) + cw(100) + cw(200) + ccw(300) + ccw(400)

    results = feed(decoder, events)

    assert results[3::4] == [1, 1, 1, -1, -1]
    assert sum(results) == 1
    assert all(r == 0 for i, r in enumerate(results) if i % 4 != 3)


def test_partial_excursion_reports_nothing_until_rest():
    assert feed(QuadratureDecoder(), cw()[:3]) == [0, 0, 0]


def test_ambiguous_with_short_final_gap_is_clockwise():
    assert feed(QuadratureDecoder(), ambiguous(0.5))[-1] == 1


def test_ambiguous_with_zero_final_gap_is_clockwise():
    assert feed(QuadratureDecoder(), ambiguous(0.0))[-1] == 1


def test_ambiguous_with_long_final_gap_is_counter_clockwise():
    assert feed(QuadratureDecoder(), ambiguous(12.0))[-1] == -1


def test_ambiguous_intermediate_updates_report_nothing():
    assert feed(QuadratureDecoder(), ambiguous(0.5))[:3] == [0, 0, 0]


def test_ambiguous_just_below_snap_threshold_is_clockwise():
    decoder = QuadratureDecoder()
    events = [
        (0, 0, 0.0),
        (1, 0, 10.0),
        (0, 0, 20.0),
    ]
    feed(decoder, events)

    assert decoder.update(0, 1, ns(20.0) + SNAP_NS - 1) == 1


def test_ambiguous_at_snap_threshold_is_counter_clockwise():
    decoder = QuadratureDecoder()
    feed(decoder, [(0, 0, 0.0), (1, 0, 10.0), (0, 0, 20.0)])

    assert decoder.update(0, 1, ns(20.0) + SNAP_NS) == -1


def test_ambiguous_just_above_snap_threshold_is_counter_clockwise():
    decoder = QuadratureDecoder()
    feed(decoder, [(0, 0, 0.0), (1, 0, 10.0), (0, 0, 20.0)])

    assert decoder.update(0, 1, ns(20.0) + SNAP_NS + 1) == -1


def test_ambiguous_followed_by_clean_detent_counts_both():
    decoder = QuadratureDecoder()
    results = feed(decoder, ambiguous(0.5) + cw(100))

    assert results[3] == 1
    assert results[7] == 1


def test_glitch_inside_counter_clockwise_excursion_is_dropped():
    events = [
        (1, 1, 0.0),
        (1, 0, 10.0),
        (1, 1, 10.027),
        (1, 0, 10.054),
        (0, 0, 20.0),
        (0, 1, 30.0),
    ]

    assert feed(QuadratureDecoder(), events) == [0, 0, 0, 0, 0, -1]


def test_glitch_inside_clockwise_excursion_is_dropped():
    events = [
        (0, 0, 0.0),
        (1, 0, 10.0),
        (0, 0, 10.027),
        (1, 0, 10.054),
        (1, 1, 20.0),
        (0, 1, 30.0),
    ]

    assert feed(QuadratureDecoder(), events) == [0, 0, 0, 0, 0, 1]


def test_glitch_at_rest_reports_nothing():
    events = [(0, 0, 0.0), (0, 1, 0.03)]

    assert feed(QuadratureDecoder(), events) == [0, 0]


def test_glitch_at_rest_does_not_disturb_following_detent():
    results = feed(QuadratureDecoder(), [(0, 0, 0.0), (0, 1, 0.03)] + cw(100))

    assert results[-1] == 1
    assert sum(results) == 1


def test_wobble_back_to_rest_reports_nothing():
    events = [(0, 0, 0.0), (0, 1, 10.0)]

    assert feed(QuadratureDecoder(), events) == [0, 0]


def test_wobble_on_other_side_reports_nothing():
    events = [(1, 1, 0.0), (0, 1, 10.0)]

    assert feed(QuadratureDecoder(), events) == [0, 0]


def test_wobble_does_not_disturb_following_detent():
    results = feed(QuadratureDecoder(), [(0, 0, 0.0), (0, 1, 10.0)] + cw(100))

    assert results[-1] == 1
    assert sum(results) == 1


def test_unchanged_levels_report_nothing_at_rest():
    decoder = QuadratureDecoder()

    assert decoder.update(0, 1, ns(1.0)) == 0
    assert decoder.update(0, 1, ns(2.0)) == 0


def test_unchanged_levels_inside_excursion_change_nothing():
    events = [
        (0, 0, 0.0),
        (0, 0, 1.0),
        (1, 0, 10.0),
        (1, 0, 11.0),
        (1, 1, 20.0),
        (1, 1, 21.0),
        (0, 1, 30.0),
    ]

    assert feed(QuadratureDecoder(), events) == [0, 0, 0, 0, 0, 0, 1]


def test_unchanged_levels_do_not_move_the_last_tick():
    events = [
        (0, 0, 0.0),
        (1, 0, 10.0),
        (0, 0, 20.0),
        (0, 0, 30.0),
        (0, 1, 31.0),
    ]

    assert feed(QuadratureDecoder(), events)[-1] == -1


def test_overflowing_excursion_is_discarded():
    states = [(0, 0), (1, 0)] * ((MAX_EXCURSION + 2) // 2 + 1)
    events = timed(states) + [(0, 1, 10.0 * len(states))]

    results = feed(QuadratureDecoder(), events)

    assert len(states) > MAX_EXCURSION
    assert results == [0] * len(events)


def test_clean_detent_after_overflow_counts():
    states = [(0, 0), (1, 0)] * ((MAX_EXCURSION + 2) // 2 + 1)
    overflow = timed(states) + [(0, 1, 10.0 * len(states))]
    decoder = QuadratureDecoder()

    feed(decoder, overflow)

    assert feed(decoder, cw(1000)) == [0, 0, 0, 1]
    assert feed(decoder, ccw(2000)) == [0, 0, 0, -1]


def test_custom_rest_clockwise():
    decoder = QuadratureDecoder(rest=(1, 1))
    states = [(0, 1), (0, 0), (1, 0), (1, 1)]

    assert feed(decoder, timed(states)) == [0, 0, 0, 1]


def test_custom_rest_counter_clockwise():
    decoder = QuadratureDecoder(rest=(1, 1))
    states = [(1, 0), (0, 0), (0, 1), (1, 1)]

    assert feed(decoder, timed(states)) == [0, 0, 0, -1]


def test_custom_rest_ambiguous_uses_timing():
    states = [(0, 1), (0, 0), (0, 1), (1, 1)]

    fast = timed(states[:3]) + [(1, 1, 20.5)]
    slow = timed(states[:3]) + [(1, 1, 32.0)]

    assert feed(QuadratureDecoder(rest=(1, 1)), fast)[-1] == 1
    assert feed(QuadratureDecoder(rest=(1, 1)), slow)[-1] == -1


def mirror_ambiguous(final_gap_ms, start_ms=0.0):
    return [
        (1, 1, start_ms),
        (1, 0, start_ms + 10),
        (1, 1, start_ms + 20),
        (0, 1, start_ms + 20 + final_gap_ms),
    ]


@pytest.mark.parametrize("final_gap_ms", [0.5, 20.0])
def test_mirror_shape_is_not_decided_by_timing(final_gap_ms):
    assert feed(QuadratureDecoder(), mirror_ambiguous(final_gap_ms)) == [0, 0, 0, 0]


@pytest.mark.parametrize("final_gap_ms", [0.5, 20.0])
def test_custom_rest_mirror_shape_is_not_decided_by_timing(final_gap_ms):
    events = timed([(1, 0), (0, 0), (1, 0)]) + [(1, 1, 20 + final_gap_ms)]

    assert feed(QuadratureDecoder(rest=(1, 1)), events) == [0, 0, 0, 0]


def test_half_turn_backing_off_is_indistinguishable_from_counter_clockwise_detent():
    events = [(0, 0, 0.0), (1, 0, 10.0), (0, 0, 20.0), (0, 1, 40.0)]

    assert feed(QuadratureDecoder(), events)[-1] == -1


def padded_clockwise(back_and_forths):
    cycle = [(0, 1), (0, 0), (1, 0), (1, 1)]
    positions = [1, 2] * back_and_forths + [3, 4]
    return timed([cycle[p % 4] for p in positions])


def test_excursion_of_exactly_max_states_still_decodes():
    events = padded_clockwise((MAX_EXCURSION - 2) // 2)

    assert len(events) == MAX_EXCURSION
    assert feed(QuadratureDecoder(), events)[-1] == 1


def test_excursion_longer_than_max_states_is_discarded():
    events = padded_clockwise((MAX_EXCURSION - 2) // 2 + 1)

    assert len(events) == MAX_EXCURSION + 2
    assert feed(QuadratureDecoder(), events) == [0] * len(events)


def test_custom_snap_ns_raises_threshold():
    decoder = QuadratureDecoder(snap_ns=ns(20.0))

    assert feed(decoder, ambiguous(10.0))[-1] == 1


def test_custom_snap_ns_lowers_threshold():
    decoder = QuadratureDecoder(snap_ns=ns(1.0))

    assert feed(decoder, ambiguous(2.0))[-1] == -1


def test_custom_glitch_ns_drops_longer_bounce():
    events = [
        (0, 0, 0.0),
        (1, 0, 10.0),
        (0, 0, 13.0),
        (1, 0, 14.0),
        (1, 1, 20.0),
        (0, 1, 30.0),
    ]

    assert feed(QuadratureDecoder(glitch_ns=ns(5.0)), events)[-1] == 1


def test_start_away_from_rest_first_partial_excursion_reports_nothing():
    decoder = QuadratureDecoder(state=(0, 0))

    assert decoder.update(0, 1, ns(10.0)) == 0


def test_start_away_from_rest_then_detents_count():
    decoder = QuadratureDecoder(state=(0, 0))

    results = feed(decoder, [(0, 1, 10.0)] + cw(100) + ccw(200))

    assert results == [0, 0, 0, 0, 1, 0, 0, 0, -1]


def test_start_away_from_rest_through_other_states_reports_nothing():
    decoder = QuadratureDecoder(state=(1, 0))

    results = feed(decoder, [(1, 1, 10.0), (0, 1, 20.0)])

    assert results == [0, 0]


def test_state_defaults_to_rest():
    explicit = QuadratureDecoder(state=REST)
    default = QuadratureDecoder()

    assert feed(explicit, cw()) == feed(default, cw())


def parse_capture(path):
    events = []
    for line in path.read_text().splitlines():
        match = EVENT.match(line)
        if match is None or match.group(2) not in ("A", "B"):
            continue
        tick = int(float(match.group(1)) * 1_000_000)
        events.append((int(match.group(3)), int(match.group(4)), tick))
    return events


CAPTURES = [
    ("ec11_slow_5cw_5ccw_fast_8cw.txt", 13, 5),
    ("ec11_fast_24cw_24ccw.txt", 24, 24),
    ("ec11_mixed_11cw_13ccw.txt", 11, 13),
]


@pytest.mark.parametrize("name, expected_cw, expected_ccw", CAPTURES)
def test_replay_capture_matches_ground_truth(name, expected_cw, expected_ccw):
    events = parse_capture(DATA_DIR / name)
    decoder = QuadratureDecoder()

    results = [decoder.update(a, b, tick) for a, b, tick in events]

    assert events
    assert results.count(1) == expected_cw
    assert results.count(-1) == expected_ccw
