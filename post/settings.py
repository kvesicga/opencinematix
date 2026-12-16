from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen = True)
class PostSettings:
    media: Path
    output: str
    workers: int
    nice: int
    darktable: str
    configdir: Path
    workflow: str
    styles: Path
    dng_timeout_s: float


def load_settings(path):
    with open(path) as f:
        data = yaml.safe_load(f)
    workers = int(data["workers"])
    if workers < 1:
        raise ValueError("workers must be at least 1")
    return PostSettings(
        media = Path(data["media"]),
        output = str(data["output"]),
        workers = workers,
        nice = int(data["nice"]),
        darktable = str(data["darktable"]),
        configdir = Path(data["configdir"]).expanduser(),
        workflow = str(data["workflow"]),
        styles = Path(data["styles"]),
        dng_timeout_s = float(data["dng_timeout_s"]),
    )
