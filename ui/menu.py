class Menu:
    def __init__(self, entries):
        self.entries = entries
        self.index = 0
        self.top = 0

    @property
    def selected(self):
        return self.entries[self.index]

    def rotate(self, steps):
        self.index = (self.index + steps) % len(self.entries)

    def _adjust_window(self, capacity):
        if self.index < self.top:
            self.top = self.index
        elif self.index >= self.top + capacity:
            self.top = self.index - capacity + 1
        self.top = max(0, min(self.top, len(self.entries) - capacity))

    def lines(self, capacity = None):
        result = []
        for idx, entry in enumerate(self.entries):
            if idx == self.index:
                prefix = "> "
            else:
                prefix = "  "
            result.append(prefix + entry)

        if capacity is None:
            return result

        self._adjust_window(capacity)
        return result[self.top:self.top + capacity]
