from ui.menu import Menu


class MenuController:
    def __init__(self, registry, camera):
        self.registry = registry
        self.camera = camera

        self.parameter_names = [
            name for name, definition in registry.parameters.items()
            if definition.get("menu", True)
        ]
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

    def view(self, capacity = None):
        return self._active_menu().view(capacity)

    def rotate(self, steps):
        self._active_menu().rotate(steps)

        if self._mode == "edit":
            self._write_if_immediate()

    def _selected_parameter(self):
        index = self.browse_menu.index
        return self.parameter_names[index]

    def _write_if_immediate(self):
        parameter = self._selected_parameter()

        if self.registry.needs_confirm(parameter):
            return

        value = self.edit_values[self.edit_menu.index]
        self.camera.set(parameter, value)

    def press(self):
        if self._mode == "browse":
            self._enter_edit()
        else:
            self._leave_edit()

    def _leave_edit(self):
        parameter = self._selected_parameter()

        if self.registry.needs_confirm(parameter):
            value = self.edit_values[self.edit_menu.index]
            self.camera.set(parameter, value)

        self._mode = "browse"

    def _enter_edit(self):
        parameter = self._selected_parameter()
        definition = self.registry.parameters[parameter]

        if definition["type"] == "mode":
            self.edit_values = list(self.registry.modes.keys())
            labels = self.edit_values
        elif definition["type"] == "enum":
            self.edit_values = list(definition["values"].keys())
            labels = [str(definition["values"][v]) for v in self.edit_values]
        elif definition["type"] == "preset":
            self.edit_values = list(self.registry.presets.keys())
            labels = [self.registry.presets[v]["label"] for v in self.edit_values]
        elif definition["type"] == "choice":
            self.edit_values = list(definition["values"])
            labels = [v.upper() for v in self.edit_values]
        elif definition["type"] == "white_balance":
            self.edit_values = list(definition["values"])
            labels = ["AUTO" if v == "auto" else f"{v}K" for v in self.edit_values]
        else:
            self.edit_values = definition["values"]
            labels = [str(v) for v in self.edit_values]

        self.edit_menu = Menu(labels)
        self._mode = "edit"

        current = self._read_current_value(parameter)
        if current in self.edit_values:
            self.edit_menu.index = self.edit_values.index(current)

    def _read_current_value(self, parameter):
        return self.camera.get(parameter)
