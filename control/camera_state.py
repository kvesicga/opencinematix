from core.white_balance import kelvin_to_gains


class CameraState:
    def __init__(self, registry, client, on_change = None):
        self.registry = registry
        self.client = client
        self.on_change = on_change

        if on_change:
            self.client.on_change = self._handle_change

    def _handle_change(self, key, value):
        parameter = self.registry.parameter_name(key)

        if parameter is None or value is None:
            return

        converted = self.registry.convert(parameter, value)

        if converted is None:
            return

        self.on_change(parameter, converted)

    def set(self, parameter, value):
        if not self.registry.is_valid(parameter, value):
            raise ValueError(f"invalid value for {parameter}: {value}")

        if not self._may_change(parameter):
            raise RuntimeError(f"{parameter} cannot change while recording")

        if parameter == "sensor_mode":
            self._set_mode(value)
            return

        if parameter == "white_balance":
            self._set_white_balance(value)
            return

        if isinstance(value, bool):
            value = int(value)

        key = self.registry.redis_key(parameter)
        self.client.set(key, value)

    def show_preview(self, visible):
        self.client.set("preview_visible", 1 if visible else 0)

    def _set_white_balance(self, value):
        if value == "auto":
            self.client.set("awb", 1)
        else:
            r, b = kelvin_to_gains(self.registry.ct_curve, value)
            self.client.set("awb", 0)
            self.client.set("cg_rb", f"{r},{b}")

        self.client.set(self.registry.redis_key("white_balance"), value)

    def _set_mode(self, mode):
        definition = self.registry.modes[mode]
        packing = self.registry.packing

        self.client.set("width", definition["width"])
        self.client.set("height", definition["height"])
        self.client.set("mode",
                        f"{definition['width']}:{definition['height']}:{definition['bit_depth']}:{packing}"
                        )
        self.client.set("cam_init", 1)

    def _may_change(self, parameter):
        if self.registry.parameters[parameter]["live"]:
            return True

        return not self.get("is_recording")

    def get(self, parameter):

        key = self.registry.redis_key(parameter)
        value = self.client.get(key)
        
        if value is None:
            return None
        return self.registry.convert(parameter, value)
        
        

