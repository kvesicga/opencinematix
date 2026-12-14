# 0002: Decode encoder detents per excursion from rest

Status: accepted, 2026-12-14

## Context

The EC11 on the combo board (encoder and SH1106 on one PCB) misreads
rotations. A kernel `rotary-encoder` overlay did not fix it either.

Edge captures with `lgpio` timestamps show three facts. The captures are in
`tests/data/`, each with a confirmed detent count in its file name.

1. **Rest is A=0, B=1, not A=1, B=1.** Each detent is one full quadrature
   cycle of four edges. Clockwise: `01 → 00 → 10 → 11 → 01`.
   Counter-clockwise: `01 → 11 → 10 → 00 → 01`.
2. **Bounce is not the problem.** The on-board capacitors work. Glitches
   shorter than 2 ms are rare and always undo themselves.
3. **The two edges next to rest arrive out of order.** Close to the
   detent, A and B switch almost together. In about one detent in five the
   sequence becomes `01 → 00 → 10 → 00 → 01`. By order alone it fits
   both directions. Summing transitions gives zero, so the detent is lost.

The last gap of such a sequence tells the directions apart. Clockwise, the
detent snaps in and the final two edges fall within 0 to 1 ms. Counter-
clockwise, the final gap is 7 to 25 ms.

## Options

**Accumulate transitions and emit every four.** The original decoder.
Loses every out-of-order detent.

**Emit on reaching rest if the excursion went at least halfway.**
Correct on slow turns, but the ambiguous sequence always reads as
clockwise. Fast counter-clockwise turns gain wrong steps.

**Kernel `rotary-encoder` driver.** Same order problem, no access to
timing.

**Decide per excursion, with timing for the ambiguous case.** Buffer the
timed states from leaving rest to returning. Then decide once.

## Decision

Decide per excursion.

- Collect `(tick, state)` from leaving rest until rest is reached again.
- Drop glitch pairs: a state that is undone within `GLITCH_NS` (2 ms).
- Net of four transitions in one direction: one step that way.
- The ambiguous case is exactly the shape seen in the captures: rest, its
  clockwise neighbour, the opposite state, the clockwise neighbour again,
  rest. For rest `01` that is `00, 10, 00, 01`. Final gap below `SNAP_NS`
  (5 ms) is clockwise, otherwise counter-clockwise. The mirror shape never
  occurred and gives no step.
- Anything else, including wobbles: no step.
- An excursion longer than 12 states is discarded and the buffer cleared.
- Rest and both thresholds are constructor parameters. Defaults match this
  module.

The driver passes the lgpio tick (nanoseconds) to the decoder, reads the
real levels at start and never sets `bounce_time`.

## Consequences

Replaying the three confirmed captures gives exact counts. The 5 ms
threshold is empirical and module specific. Its margin is small on the
counter-clockwise side (7 ms worst case seen). A different encoder needs
a new capture and possibly a different rest state and threshold.

A half clockwise turn that backs off produces the same shape as an
out-of-order counter-clockwise detent. If it returns slowly it counts as
one counter-clockwise step. The detent spring makes this rare: past the
midpoint the knob snaps forward.

A middle state shorter than `GLITCH_NS` is removed as a glitch. An
ambiguous detent with such a short middle state is lost. The captures
contain none.

A step is reported when the detent completes, not on the first edge. At
the speeds measured this delay is below 100 ms.
