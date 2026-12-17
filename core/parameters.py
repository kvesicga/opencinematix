import yaml
from pathlib import Path


class ParameterRegistry:
    def __init__(self, path):
        with open(path) as f:
            data = yaml.safe_load(f)

        self.parameters = data["parameters"]


        sensor = data["sensor"]
        sensor_config = Path(path).parent / "sensors" / f"{sensor}.yaml"
        
        with open(sensor_config) as fn:
            sensor_data = yaml.safe_load(fn)

        self.modes = sensor_data["modes"]
        self.default_mode = sensor_data["default_mode"]
        self.packing = sensor_data["packing"]
        self.ct_curve = sensor_data.get("ct_curve")

        self.presets = {}
        if any(d["type"] == "preset" for d in self.parameters.values()):
            with open(Path(path).parent / "presets.yaml") as fl:
                presets_data = yaml.safe_load(fl)
            self.presets = {
                entry["id"]: {"label": entry["label"], "style": entry.get("style")}
                for entry in presets_data["presets"]
            }

        self.names_by_key = {
            definition["key"]: name
            for name, definition in self.parameters.items()
        }

    def redis_key(self, parameter):
        return self.parameters[parameter]["key"]

    def parameter_name(self, key):
        return self.names_by_key.get(key)

    def needs_confirm(self, parameter):
        return self.parameters[parameter].get("confirm", False)

    def is_valid(self, parameter, value):
        definition = self.parameters[parameter]

        if definition["type"] == "mode":
            return value in self.modes

        if definition["type"] == "preset":
            return isinstance(value, str) and value in self.presets

        if definition["type"] == "choice":
            return isinstance(value, str) and value in definition["values"]

        if definition["type"] == "bool":
            return isinstance(value, bool)

        if definition["type"] == "white_balance":
            if isinstance(value, str):
                return value == "auto" and "auto" in definition["values"]
            return type(value) is int and value in definition["values"]

        else:
            return value in definition["values"]


    def _mode_key(self, value):
        if value in self.modes:
            return value

        fields = str(value).split(":")
        if len(fields) != 4:
            return None

        try:
            width, height, bit_depth = (int(field) for field in fields[:3])
        except ValueError:
            return None

        for key, mode in self.modes.items():
            if (mode["width"], mode["height"], mode["bit_depth"]) == (width, height, bit_depth):
                return key
        return None

    def convert(self, parameter, value):
        definition = self.parameters[parameter]
        
        if definition["type"] == "mode":
            return self._mode_key(value)

        if definition["type"] == "preset":
            return str(value)

        if definition["type"] == "choice":
            return value

        if definition["type"] == "bool":
            if value == "1":
                return True
            return False

        if definition["type"] == "white_balance":
            if value == "auto":
                return "auto"
            return int(value)

        if definition["type"] == "int" or definition["type"] == "enum":
            return int(value)

        if definition["type"] == "float":
            return float(value)

        raise ValueError(f"unknown type: {definition['type']}")

        


