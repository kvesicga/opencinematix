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

    def view(self, capacity = None):
        if capacity is None:
            return list(self.entries), self.index

        self._adjust_window(capacity)
        window = self.entries[self.top:self.top + capacity]
        return window, self.index - self.top
