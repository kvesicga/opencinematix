from pathlib import Path

import yaml

from post.settings import load_settings

BASE = {
    "media": "/media/RAW",
    "output": "JPEG",
    "workers": 2,
    "nice": 10,
    "darktable": "darktable-cli",
    "configdir": "~/.cache/opencinematix/darktable",
    "workflow": "display-referred",
    "styles": "post/styles",
    "dng_timeout_s": 30,
}


def write_post(root, **changes):
    folder = root / "config"
    folder.mkdir(exist_ok = True)
    path = folder / "post.yaml"
    path.write_text(yaml.safe_dump({**BASE, **changes}))
    return path


def test_relative_styles_resolve_against_repository_root(tmp_path):
    settings = load_settings(write_post(tmp_path, styles = "post/styles"))

    assert settings.styles == tmp_path / "post" / "styles"


def test_relative_styles_ignore_the_working_directory(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    path = write_post(repo)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    settings = load_settings(path)

    assert settings.styles == repo / "post" / "styles"


def test_relative_styles_work_with_a_relative_config_path(tmp_path, monkeypatch):
    write_post(tmp_path)
    monkeypatch.chdir(tmp_path)

    settings = load_settings("config/post.yaml")

    assert settings.styles.resolve() == (tmp_path / "post" / "styles").resolve()


def test_absolute_styles_are_kept(tmp_path):
    settings = load_settings(write_post(tmp_path, styles = "/opt/styles"))

    assert settings.styles == Path("/opt/styles")


def test_styles_is_a_path(tmp_path):
    assert isinstance(load_settings(write_post(tmp_path)).styles, Path)


def test_configdir_still_expands_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    settings = load_settings(write_post(tmp_path, configdir = "~/dt"))

    assert settings.configdir == tmp_path / "dt"


def test_real_config_styles_point_into_the_repository():
    root = Path(__file__).resolve().parent.parent
    settings = load_settings(root / "config" / "post.yaml")

    assert settings.styles == root / "post" / "styles"
    assert settings.styles.is_dir()
