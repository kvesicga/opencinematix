from ui.menu import Menu


class MenuController:
    def __init__(self, parameters):
        self.parameters = parameters
        self.browse_menu = Menu(list(parameters.keys()))
        self.edit_menu = None
        self._mode = "browse"

    @property
    def mode(self):
        return self._mode

    def _active_menu(self):
        if self._mode == "browse":
            return self.browse_menu

        return self.edit_menu

    def lines(self):
        return self._active_menu().lines()

    def rotate(self, steps):
        self._active_menu().rotate(steps)

    def press(self):
        if self._mode == "browse":
            name = self.browse_menu.selected
            values = self.parameters[name]
            self.edit_menu = Menu([str(v) for v in values])
            self._mode = "edit"
        else:
            self._mode = "browse"
