class Menu:
    def __init__(self, entries):
        self.entries = entries
        self.index = 0

    @property
    def selected(self):
        return self.entries[self.index]
        
    def rotate(self, steps):
        self.index = (self.index + steps) % len(self.entries)

    def lines(self):
        result = []
        for idx, entry in enumerate(self.entries):
            if idx == self.index:
                prefix = "> "
            else:
                prefix = "  "
            result.append(prefix + entry)
        return result
                
                
