from ui.menu import Menu


class MenuController:
    def __init__(self, registry, camera):
        self.registry = registry
        self.camera = camera

        self.parameter_names = list(registry.parameters.keys())
        labels = [registry.parameters[name]["label"] for name in self.parameter_names]

        self.browse_menu = Menu(labels)
        self.edit_menu = None
        self.edit_values = None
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

    def _selected_parameter(self):
        index = self.browse_menu.index
        return self.parameter_names[index]

    def press(self):
        if self._mode == "browse":
            self._enter_edit()
        else:
            self._mode = "browse"

    def _enter_edit(self):
        parameter = self._selected_parameter()
        definition = self.registry.parameters[parameter]

        self.edit_values = definition["values"]
        labels = [str(v) for v in self.edit_values]

        self.edit_menu = Menu(labels)
        self._mode = "edit"
