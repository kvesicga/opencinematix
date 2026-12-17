from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen = True)
class ChromaSettings:
    scale: int = 4
    radius: int = 2
    eps: float = 50.0
    quality: int = 95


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
    chroma: ChromaSettings = ChromaSettings()


def load_settings(path):
    root = Path(path).resolve().parent.parent
    with open(path) as f:
        data = yaml.safe_load(f)
    workers = int(data["workers"])
    if workers < 1:
        raise ValueError("workers must be at least 1")
    chroma = data.get("chroma") or {}
    return PostSettings(
        media = Path(data["media"]),
        output = str(data["output"]),
        workers = workers,
        nice = int(data["nice"]),
        darktable = str(data["darktable"]),
        configdir = Path(data["configdir"]).expanduser(),
        workflow = str(data["workflow"]),
        styles = root / data["styles"],
        dng_timeout_s = float(data["dng_timeout_s"]),
        chroma = ChromaSettings(
            scale = int(chroma.get("scale", 4)),
            radius = int(chroma.get("radius", 2)),
            eps = float(chroma.get("eps", 50.0)),
            quality = int(chroma.get("quality", 95)),
        ),
    )
