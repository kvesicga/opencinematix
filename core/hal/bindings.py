from types import SimpleNamespace

import yaml

from core.hal import registry


def _freeze(value):
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    if isinstance(value, dict):
        return {k: _freeze(v) for k, v in value.items()}
    return value


def _section(data, name):
    if name not in data:
        raise ValueError(f"missing section: {name}")
    if not isinstance(data[name], list):
        raise ValueError(f"{name} must be a list")
    return data[name]


def _load_devices(items):
    devices = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("device must be a mapping")
        device_id = item.get("id")
        if not isinstance(device_id, str):
            raise ValueError(f"device needs a string id: {item}")
        if device_id in devices:
            raise ValueError(f"duplicate device id: {device_id}")
        if "driver" not in item:
            raise ValueError(f"device {device_id} has no driver")
        registry.capabilities(item["driver"])
        config = item.get("config")
        if config is None:
            config = {}
        if not isinstance(config, dict):
            raise ValueError(f"config of device {device_id} must be a mapping")
        devices[device_id] = {"driver": item["driver"], "config": _freeze(config)}
    return devices


def _load_bindings(items, devices, targets):
    bindings = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("binding must be a mapping")
        for key in ("from", "to"):
            if key not in item:
                raise ValueError(f"binding has no {key}: {item}")
            if not isinstance(item[key], str):
                raise ValueError(f"binding {key} must be a string: {item}")
        source, target = item["from"], item["to"]
        if source not in devices:
            raise ValueError(f"binding to {target} is from unknown device: {source}")
        if target not in targets:
            raise ValueError(f"binding to unknown target: {target}")
        if target in bindings:
            raise ValueError(f"target bound twice: {target}")
        needed = targets[target][0]
        if needed not in registry.capabilities(devices[source]["driver"]):
            raise ValueError(f"device {source} cannot drive {target}, needs {needed}")
        options = {k: v for k, v in item.items() if k not in ("from", "to")}
        bindings[target] = {"device": source, "options": options}
    return bindings


def load_controls(path, targets):
    with open(path) as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError("controls file must be a mapping")

    devices = _load_devices(_section(data, "devices"))
    bindings = _load_bindings(_section(data, "bindings"), devices, targets)

    for target, (_, required) in targets.items():
        if required and target not in bindings:
            raise ValueError(f"required target not bound: {target}")

    return SimpleNamespace(devices = devices, bindings = bindings)
