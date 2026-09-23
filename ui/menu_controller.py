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
        else:
            self.edit_values = definition["values"]
            labels = [str(v) for v in self.edit_values]

        self.edit_menu = Menu(labels)
        self._mode = "edit"

        current = self._read_current_value(parameter)
        if current in self.edit_values:
            self.edit_menu.index = self.edit_values.index(current)

    def _read_current_value(self, parameter):
        key = self.registry.redis_key(parameter)
        raw = self.camera.get(key)

        if raw is None:
            return None

        return self.registry.convert(parameter, raw)
