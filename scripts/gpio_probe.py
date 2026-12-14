#!/usr/bin/env python3
import argparse
import time
from collections import Counter

import lgpio

PINS = {17: "A", 27: "B", 22: "SW", 5: "TRIG"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("seconds", type=float, nargs="?", default=20)
    parser.add_argument("--log", default="gpio_probe.log")
    args = parser.parse_args()

    handle = lgpio.gpiochip_open(0)
    events = []

    def on_edge(chip, gpio, level, tick):
        events.append((tick, gpio, level))

    callbacks = []
    for pin in PINS:
        lgpio.gpio_claim_alert(handle, pin, lgpio.BOTH_EDGES, lgpio.SET_PULL_UP)
        callbacks.append(lgpio.callback(handle, pin, lgpio.BOTH_EDGES, on_edge))

    start = {pin: lgpio.gpio_read(handle, pin) for pin in PINS}
    print("start levels:", {PINS[p]: v for p, v in start.items()})
    print(f"recording {args.seconds:.0f} s ...", flush=True)
    time.sleep(args.seconds)

    for cb in callbacks:
        cb.cancel()
    end = {pin: lgpio.gpio_read(handle, pin) for pin in PINS}
    lgpio.gpiochip_close(handle)

    events.sort()
    report(start, end, events, args.log)


def report(start, end, events, log_path):
    level = dict(start)
    t0 = events[0][0] if events else 0
    last_tick = {}
    gaps = {pin: [] for pin in PINS}
    ab_states = []
    rest_states = Counter()
    last_ab_change = None
    watchdogs = 0

    with open(log_path, "w") as log:
        for tick, gpio, lvl in events:
            if lvl not in (0, 1):
                watchdogs += 1
                continue
            if gpio in last_tick:
                gaps[gpio].append(tick - last_tick[gpio])
            last_tick[gpio] = tick
            level[gpio] = lvl
            ab = (level[17], level[27])
            log.write(f"{(tick - t0) / 1e6:12.3f} ms  {PINS[gpio]:4} -> {lvl}  AB={ab[0]}{ab[1]}\n")
            if gpio in (17, 27):
                if last_ab_change is not None and ab_states and tick - last_ab_change[0] > 50_000_000:
                    rest_states[ab_states[-1]] += 1
                ab_states.append(ab)
                last_ab_change = (tick,)

    if ab_states:
        rest_states[ab_states[-1]] += 1

    print("end levels:  ", {PINS[p]: v for p, v in end.items()})
    print("events:", len(events), "non-level callbacks:", watchdogs)
    for pin, name in PINS.items():
        g = gaps[pin]
        count = sum(1 for _, p, l in events if p == pin and l in (0, 1))
        if not count:
            print(f"  {name:4}: no edges")
            continue
        short = sum(1 for x in g if x < 1_000_000)
        min_us = min(g) / 1000 if g else float("nan")
        print(f"  {name:4}: {count} edges, min gap {min_us:.0f} us, gaps < 1 ms: {short}")
    print("AB rest states (held > 50 ms):", dict(rest_states))
    print("full log:", log_path)


if __name__ == "__main__":
    main()
