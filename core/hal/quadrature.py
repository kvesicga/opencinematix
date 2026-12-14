REST = (0, 1)
GLITCH_NS = 2_000_000
SNAP_NS = 5_000_000
MAX_EXCURSION = 12

CYCLE = [(0, 1), (0, 0), (1, 0), (1, 1)]


def _direction(old, new):
    delta = (CYCLE.index(new) - CYCLE.index(old)) % 4
    return {1: 1, 3: -1}.get(delta, 0)


class QuadratureDecoder:

    def __init__(self, rest = REST, state = None, glitch_ns = GLITCH_NS, snap_ns = SNAP_NS):
        self.rest = rest
        self.state = rest if state is None else state
        self.glitch_ns = glitch_ns
        self.snap_ns = snap_ns
        self.excursion = []
        self.discarded = self.state != rest

    def update(self, a, b, tick):
        new_state = (a, b)

        if new_state == self.state:
            return 0

        self.state = new_state

        if not self.discarded:
            if len(self.excursion) >= MAX_EXCURSION:
                self.excursion = []
                self.discarded = True
            else:
                self.excursion.append((tick, new_state))

        if new_state != self.rest:
            return 0

        result = 0 if self.discarded else self._decide()
        self.excursion = []
        self.discarded = False
        return result

    def _drop_glitches(self):
        entries = list(self.excursion)
        found = True

        while found:
            found = False
            for i in range(len(entries) - 1):
                before = entries[i - 1][1] if i > 0 else self.rest
                if entries[i + 1][1] == before and entries[i + 1][0] - entries[i][0] < self.glitch_ns:
                    del entries[i:i + 2]
                    found = True
                    break

        return entries

    def _decide(self):
        entries = self._drop_glitches()
        previous = self.rest
        total = 0

        for _, state in entries:
            total += _direction(previous, state)
            previous = state

        if abs(total) >= 4:
            return 1 if total > 0 else -1

        if [state for _, state in entries] == self._ambiguous_shape():
            return 1 if entries[-1][0] - entries[-2][0] < self.snap_ns else -1

        return 0

    def _ambiguous_shape(self):
        start = CYCLE.index(self.rest)
        neighbour = CYCLE[(start + 1) % 4]
        opposite = CYCLE[(start + 2) % 4]
        return [neighbour, opposite, neighbour, self.rest]
