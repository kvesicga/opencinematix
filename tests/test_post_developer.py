import builtins
import dataclasses
import logging
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml
from PIL import Image

from post.developer import Developer
from post.settings import PostSettings, load_settings

CONFIG = Path(__file__).resolve().parent.parent / "config" / "post.yaml"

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


def write_yaml(tmp_path, **changes):
    data = {**BASE, **changes}
    for key in [k for k, v in changes.items() if v is None]:
        del data[key]
    path = tmp_path / "post.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


class FakeProcess:
    def __init__(self, returncode=0, create=None):
        self.returncode = returncode
        self.create = create
        self.waited = False

    def wait(self):
        self.waited = True
        if self.create is not None:
            self.create.parent.mkdir(parents=True, exist_ok=True)
            self.create.write_bytes(b"jpeg")
        return self.returncode


class FakePopen:
    def __init__(self, process=None, error=None):
        self.process = process or FakeProcess()
        self.error = error
        self.calls = []

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if self.error:
            raise self.error
        return self.process


class FakeRun:
    def __init__(self, on_call=None):
        self.calls = []
        self.on_call = on_call

    def __call__(self, args, **kwargs):
        self.calls.append((args, kwargs))
        if self.on_call:
            self.on_call()
        return subprocess.CompletedProcess(args, 1)


class FakeImport:
    def __init__(self, names=None):
        self.calls = []
        self.names = names if names is not None else []

    def __call__(self, db_path, paths):
        self.calls.append((db_path, list(paths)))
        return list(self.names)


class FakeNR:
    def __init__(self, result=True):
        self.calls = []
        self.result = result

    def __call__(self, db_path, names):
        self.calls.append((db_path, list(names)))
        return self.result


@pytest.fixture
def styles_dir(tmp_path):
    root = tmp_path / "styles"
    (root / "pack" / "deep").mkdir(parents=True)
    (root / "b.dtstyle").write_text("b")
    (root / "a.dtstyle").write_text("a")
    (root / "pack" / "c.dtstyle").write_text("c")
    (root / "pack" / "deep" / "d.dtstyle").write_text("d")
    (root / "readme.txt").write_text("x")
    (root / "pack" / "notes.md").write_text("x")
    return root


@pytest.fixture
def settings(tmp_path, styles_dir):
    return PostSettings(
        media=tmp_path / "media",
        output="JPEG",
        workers=2,
        nice=10,
        darktable="darktable-cli",
        configdir=tmp_path / "cfg",
        workflow="display-referred",
        styles=styles_dir,
        dng_timeout_s=30.0,
    )


@pytest.fixture
def popen():
    return FakePopen()


@pytest.fixture
def run():
    return FakeRun()


@pytest.fixture
def importer():
    return FakeImport()


@pytest.fixture
def nr():
    return FakeNR()


@pytest.fixture
def developer(settings, popen, run, importer, nr):
    return Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr)


@pytest.fixture
def dng(tmp_path):
    path = tmp_path / "media" / "clip_0001" / "frame.dng"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"dng")
    return path


def test_load_settings_real_config():
    settings = load_settings(CONFIG)
    assert settings.media == Path("/media/RAW")
    assert settings.output == "JPEG"
    assert settings.workers == 2
    assert settings.nice == 10
    assert settings.darktable == "darktable-cli"
    assert settings.configdir == Path.home() / ".cache/opencinematix/darktable"
    assert settings.workflow == "display-referred"
    assert settings.styles == Path("post/styles")
    assert settings.dng_timeout_s == 30
    assert settings.chroma.scale == 4
    assert settings.chroma.radius == 2
    assert settings.chroma.eps == 50
    assert settings.chroma.quality == 95


def test_load_settings_chroma_defaults_when_block_missing(tmp_path):
    chroma = load_settings(write_yaml(tmp_path)).chroma
    assert (chroma.scale, chroma.radius, chroma.eps, chroma.quality) == (4, 2, 50, 95)
    assert isinstance(chroma.eps, float)


def test_load_settings_reads_chroma_block(tmp_path):
    chroma = load_settings(
        write_yaml(tmp_path, chroma={"scale": 2, "radius": 3, "eps": 12.5, "quality": 80})
    ).chroma
    assert chroma.scale == 2
    assert chroma.radius == 3
    assert chroma.eps == 12.5
    assert chroma.quality == 80


def test_load_settings_types(tmp_path):
    settings = load_settings(write_yaml(tmp_path))
    assert isinstance(settings.media, Path)
    assert isinstance(settings.output, str)
    assert isinstance(settings.workers, int)
    assert isinstance(settings.nice, int)
    assert isinstance(settings.darktable, str)
    assert isinstance(settings.configdir, Path)
    assert isinstance(settings.workflow, str)
    assert isinstance(settings.styles, Path)
    assert isinstance(settings.dng_timeout_s, float)


def test_load_settings_expands_configdir(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    settings = load_settings(write_yaml(tmp_path, configdir="~/dt"))
    assert settings.configdir == tmp_path / "dt"


def test_load_settings_keeps_relative_styles(tmp_path):
    settings = load_settings(write_yaml(tmp_path, styles="my/styles"))
    assert settings.styles == Path("my/styles")
    assert not settings.styles.is_absolute()


def test_load_settings_reads_custom_values(tmp_path):
    settings = load_settings(
        write_yaml(
            tmp_path,
            media=str(tmp_path / "m"),
            output="OUT",
            workers=4,
            nice=5,
            darktable="dt",
            workflow="scene-referred",
            dng_timeout_s=1.5,
        )
    )
    assert settings.media == tmp_path / "m"
    assert settings.output == "OUT"
    assert settings.workers == 4
    assert settings.nice == 5
    assert settings.darktable == "dt"
    assert settings.workflow == "scene-referred"
    assert settings.dng_timeout_s == 1.5


def test_settings_are_frozen(tmp_path):
    settings = load_settings(write_yaml(tmp_path))
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.workers = 5


@pytest.mark.parametrize("workers", [0, -1])
def test_load_settings_rejects_bad_workers(tmp_path, workers):
    with pytest.raises(ValueError):
        load_settings(write_yaml(tmp_path, workers=workers))


@pytest.mark.parametrize("key", list(BASE))
def test_load_settings_missing_key(tmp_path, key):
    with pytest.raises((KeyError, ValueError)):
        load_settings(write_yaml(tmp_path, **{key: None}))


def test_output_and_partial_dirs(developer, settings):
    assert developer.output_dir == settings.media / "JPEG"
    assert developer.partial_dir == settings.media / "JPEG" / ".partial"


def test_output_path_named_after_clip_folder(developer, settings, dng):
    assert developer.output_path(dng) == settings.media / "JPEG" / "clip_0001.jpg"


def test_command_with_style(developer, settings, dng, tmp_path):
    partial = tmp_path / "p.jpg"
    configdir = tmp_path / "cfg" / "w0"
    assert developer.command(dng, partial, "my|style", configdir) == [
        "ionice",
        "-c",
        "3",
        "darktable-cli",
        str(dng),
        str(partial),
        "--style",
        "my|style",
        "--core",
        "--configdir",
        str(configdir),
        "--library",
        ":memory:",
        "--conf",
        "plugins/darkroom/workflow=display-referred",
    ]


@pytest.mark.parametrize("style", [None, ""])
def test_command_without_style(developer, dng, tmp_path, style):
    partial = tmp_path / "p.jpg"
    configdir = tmp_path / "cfg" / "w0"
    assert developer.command(dng, partial, style, configdir) == [
        "ionice",
        "-c",
        "3",
        "darktable-cli",
        str(dng),
        str(partial),
        "--core",
        "--configdir",
        str(configdir),
        "--library",
        ":memory:",
        "--conf",
        "plugins/darkroom/workflow=display-referred",
    ]


def test_command_keeps_full_resolution(developer, dng, tmp_path):
    command = developer.command(dng, tmp_path / "p.jpg", "s", tmp_path)
    assert "--width" not in command
    assert "--height" not in command


def test_command_uses_settings(settings, popen, run, importer, nr, dng, tmp_path):
    changed = dataclasses.replace(
        settings, nice=3, darktable="dt", workflow="scene-referred"
    )
    developer = Developer(changed, popen=popen, run=run, import_styles=importer, add_nr_styles=nr)
    command = developer.command(dng, tmp_path / "p.jpg", None, tmp_path)
    assert command[:5] == ["ionice", "-c", "3", "dt", str(dng)]
    assert "nice" not in command
    assert "-n" not in command
    assert "3" not in command[:4]
    assert command[-1] == "plugins/darkroom/workflow=scene-referred"


def test_setup_returns_worker_configdir(developer, settings):
    assert developer.setup(1) == settings.configdir / "w1"
    assert (settings.configdir / "w1").is_dir()


def test_setup_initialises_when_db_missing(developer, settings, run):
    configdir = developer.setup(0)
    assert len(run.calls) == 1
    args, kwargs = run.calls[0]
    assert args == [
        "darktable-cli",
        "/nonexistent.dng",
        str(configdir / "init.jpg"),
        "--core",
        "--configdir",
        str(configdir),
        "--library",
        ":memory:",
    ]
    assert kwargs["stdout"] == subprocess.DEVNULL
    assert kwargs["stderr"] == subprocess.DEVNULL
    assert kwargs["timeout"] == 60


def test_setup_ignores_init_return_code(developer, importer):
    developer.setup(0)
    assert len(importer.calls) == 1


def test_setup_init_timeout_is_logged_and_raised(settings, popen, importer, nr, caplog):
    def run(args, **kwargs):
        raise subprocess.TimeoutExpired(args, kwargs.get("timeout", 60))

    developer = Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr)
    with caplog.at_level("WARNING"):
        with pytest.raises(subprocess.TimeoutExpired):
            developer.setup(0)
    assert any(r.levelno >= 30 for r in caplog.records)
    assert importer.calls == []


def test_setup_skips_init_when_db_exists(developer, settings, run):
    configdir = settings.configdir / "w0"
    configdir.mkdir(parents=True)
    (configdir / "data.db").write_bytes(b"")
    developer.setup(0)
    assert run.calls == []


def test_setup_initialises_each_missing_worker(developer, settings, run):
    developer.setup(0)
    (settings.configdir / "w1").mkdir(parents=True)
    (settings.configdir / "w1" / "data.db").write_bytes(b"")
    developer.setup(1)
    developer.setup(2)
    assert len(run.calls) == 2


def test_setup_imports_styles_sorted(developer, settings, importer, styles_dir):
    configdir = developer.setup(0)
    assert importer.calls == [
        (
            configdir / "data.db",
            [
                styles_dir / "a.dtstyle",
                styles_dir / "b.dtstyle",
                styles_dir / "pack" / "c.dtstyle",
                styles_dir / "pack" / "deep" / "d.dtstyle",
            ],
        )
    ]


def test_setup_imports_even_when_db_exists(developer, settings, importer):
    configdir = settings.configdir / "w0"
    configdir.mkdir(parents=True)
    (configdir / "data.db").write_bytes(b"")
    developer.setup(0)
    assert len(importer.calls) == 1


def test_setup_imports_after_init(settings, popen, nr, styles_dir):
    order = []
    run = FakeRun(on_call=lambda: order.append("init"))

    def importer(db_path, paths):
        order.append("import")
        return []

    Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr).setup(0)
    assert order == ["init", "import"]


def test_setup_with_no_styles(settings, popen, run, importer, nr, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    changed = dataclasses.replace(settings, styles=empty)
    Developer(changed, popen=popen, run=run, import_styles=importer, add_nr_styles=nr).setup(0)
    assert importer.calls[0][1] == []


def test_develop_success_moves_file(developer, settings, popen, dng, tmp_path):
    developer.clear_partial()
    partial = developer.partial_dir / "clip_0001.jpg"
    popen.process = FakeProcess(0, create=partial)
    result = developer.develop(dng, "style", "off", tmp_path / "cfg")
    final = settings.media / "JPEG" / "clip_0001.jpg"
    assert result == final
    assert final.read_bytes() == b"jpeg"
    assert not partial.exists()


def test_develop_creates_missing_partial_dir(developer, settings, popen, dng, tmp_path):
    seen = []
    original = popen.__call__

    def spy(args, **kwargs):
        seen.append(developer.partial_dir.is_dir())
        return original(args, **kwargs)

    partial = developer.partial_dir / "clip_0001.jpg"
    popen.process = FakeProcess(0)
    popen.process.wait = lambda: (partial.write_bytes(b"jpeg"), 0)[1]
    developer.popen = spy
    assert not developer.partial_dir.exists()

    result = developer.develop(dng, "style", "off", tmp_path / "cfg")

    assert seen == [True]
    assert result == settings.media / "JPEG" / "clip_0001.jpg"
    assert result.read_bytes() == b"jpeg"


def test_develop_calls_popen_with_command(developer, popen, dng, tmp_path):
    developer.clear_partial()
    partial = developer.partial_dir / "clip_0001.jpg"
    configdir = tmp_path / "cfg"
    developer.develop(dng, "style", "off", configdir)
    args, kwargs = popen.calls[0]
    assert args == developer.command(dng, partial, "style", configdir)
    assert kwargs["stdout"] == subprocess.DEVNULL
    assert kwargs["stderr"] == subprocess.DEVNULL


def test_develop_starts_new_session(developer, popen, dng, tmp_path):
    developer.develop(dng, None, "off", tmp_path)
    assert popen.calls[0][1]["start_new_session"] is True


def test_develop_without_style_omits_style_flag(developer, popen, dng, tmp_path):
    developer.develop(dng, None, "off", tmp_path)
    assert "--style" not in popen.calls[0][0]


def test_develop_failure_removes_partial(developer, popen, dng, tmp_path):
    developer.clear_partial()
    partial = developer.partial_dir / "clip_0001.jpg"
    popen.process = FakeProcess(1, create=partial)
    assert developer.develop(dng, "style", "off", tmp_path) is None
    assert not partial.exists()
    assert not developer.output_path(dng).exists()


def test_develop_failure_without_partial(developer, popen, dng, tmp_path):
    popen.process = FakeProcess(2)
    assert developer.develop(dng, "style", "off", tmp_path) is None


def test_develop_success_code_without_file(developer, popen, dng, tmp_path):
    popen.process = FakeProcess(0)
    assert developer.develop(dng, "style", "off", tmp_path) is None
    assert not developer.output_path(dng).exists()


def test_develop_removes_stale_partial_before_start(developer, popen, dng, tmp_path):
    developer.clear_partial()
    partial = developer.partial_dir / "clip_0001.jpg"
    partial.write_bytes(b"stale")
    seen = []

    class Checking(FakeProcess):
        def wait(self):
            seen.append(partial.exists())
            return 0

    popen.process = Checking()
    assert developer.develop(dng, "style", "off", tmp_path) is None
    assert seen == [False]


def test_develop_stale_partial_not_published(developer, popen, dng, tmp_path):
    developer.clear_partial()
    (developer.partial_dir / "clip_0001.jpg").write_bytes(b"stale")
    popen.process = FakeProcess(0)
    assert developer.develop(dng, "style", "off", tmp_path) is None
    assert not developer.output_path(dng).exists()


def test_develop_on_start_receives_process(developer, popen, dng, tmp_path):
    received = []
    developer.develop(dng, "style", "off", tmp_path, on_start=received.append)
    assert received == [popen.process]


def test_develop_on_start_called_before_wait(developer, popen, dng, tmp_path):
    states = []
    developer.develop(
        dng,
        "style",
        "off",
        tmp_path,
        on_start=lambda process: states.append(process.waited),
    )
    assert states == [False]
    assert popen.process.waited


def test_develop_without_on_start(developer, dng, tmp_path):
    assert developer.develop(dng, "style", "off", tmp_path) is None


def test_develop_popen_oserror(settings, run, importer, nr, dng, tmp_path):
    popen = FakePopen(error=OSError("no such file"))
    developer = Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr)
    called = []
    assert developer.develop(dng, "style", "off", tmp_path, on_start=called.append) is None
    assert called == []


def test_develop_popen_oserror_leaves_no_partial(settings, run, importer, nr, dng, tmp_path):
    popen = FakePopen(error=FileNotFoundError("darktable-cli"))
    developer = Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr)
    developer.clear_partial()
    (developer.partial_dir / "clip_0001.jpg").write_bytes(b"stale")
    assert developer.develop(dng, "style", "off", tmp_path) is None
    assert not developer.output_path(dng).exists()


def test_develop_failure_logs_warning(developer, popen, dng, tmp_path, caplog):
    popen.process = FakeProcess(1)
    with caplog.at_level("WARNING"):
        developer.develop(dng, "style", "off", tmp_path)
    assert any(r.levelname == "WARNING" for r in caplog.records)


def test_clear_partial_creates_dirs(developer, settings):
    developer.clear_partial()
    assert (settings.media / "JPEG").is_dir()
    assert (settings.media / "JPEG" / ".partial").is_dir()


def test_clear_partial_empties_partial_dir(developer):
    developer.clear_partial()
    (developer.partial_dir / "a.jpg").write_bytes(b"x")
    (developer.partial_dir / "b.jpg").write_bytes(b"y")
    developer.clear_partial()
    assert list(developer.partial_dir.iterdir()) == []


def test_clear_partial_keeps_finished_jpegs(developer):
    developer.clear_partial()
    done = developer.output_dir / "done.jpg"
    done.write_bytes(b"x")
    (developer.partial_dir / "a.jpg").write_bytes(b"y")
    developer.clear_partial()
    assert done.read_bytes() == b"x"
    assert developer.partial_dir.is_dir()


def test_clear_partial_is_repeatable(developer):
    developer.clear_partial()
    developer.clear_partial()
    assert developer.partial_dir.is_dir()


@pytest.mark.parametrize("noise", ["off", "fast"])
def test_develop_command_is_unchanged_for_off_and_fast(developer, popen, dng, tmp_path, noise):
    configdir = tmp_path / "cfg"
    developer.develop(dng, "style", noise, configdir)
    command = popen.calls[0][0]
    partial = developer.partial_dir / "clip_0001.jpg"

    assert command == developer.command(dng, partial, "style", configdir)


def test_develop_accepts_noise_as_third_positional(developer, popen, dng, tmp_path):
    developer.develop(dng, None, "fast", tmp_path, on_start = None)


def style_arg(command):
    return command[command.index("--style") + 1] if "--style" in command else None


def test_setup_calls_add_nr_styles_with_imported_names(settings, popen, run, nr):
    importer = FakeImport(names=["s1", "s2"])
    developer = Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr)

    configdir = developer.setup(0)

    assert nr.calls == [(configdir / "data.db", ["s1", "s2"])]


def test_setup_calls_add_nr_styles_after_import(settings, popen, run, styles_dir):
    order = []

    def importer(db_path, paths):
        order.append("import")
        return ["s"]

    def nr(db_path, names):
        order.append("nr")
        return True

    Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr).setup(0)

    assert order == ["import", "nr"]


def test_high_uses_nr_style(settings, popen, run, dng, tmp_path):
    importer = FakeImport(names=["style"])
    developer = Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=FakeNR(True))
    configdir = developer.setup(0)

    developer.develop(dng, "style", "high", configdir)

    assert style_arg(popen.calls[0][0]) == "style | NR"


def test_high_without_style_uses_base_nr_style(developer, popen, dng):
    configdir = developer.setup(0)

    developer.develop(dng, None, "high", configdir)

    assert style_arg(popen.calls[0][0]) == "opencinematix | NR"


def test_high_command_differs_only_in_style(developer, popen, dng):
    configdir = developer.setup(0)
    partial = developer.partial_dir / "clip_0001.jpg"

    developer.develop(dng, "style", "high", configdir)

    assert popen.calls[0][0] == developer.command(dng, partial, "style | NR", configdir)


@pytest.mark.parametrize("noise", ["off", "fast"])
def test_off_and_fast_ignore_nr_style(developer, popen, dng, noise):
    configdir = developer.setup(0)
    partial = developer.partial_dir / "clip_0001.jpg"

    developer.develop(dng, "style", noise, configdir)
    developer.develop(dng, None, noise, configdir)

    assert popen.calls[0][0] == developer.command(dng, partial, "style", configdir)
    assert popen.calls[1][0] == developer.command(dng, partial, None, configdir)


def test_high_without_nr_falls_back_to_plain_style(settings, popen, run, importer, dng, caplog):
    developer = Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=FakeNR(False))
    configdir = developer.setup(0)

    with caplog.at_level("WARNING"):
        developer.develop(dng, "style", "high", configdir)

    assert style_arg(popen.calls[0][0]) == "style"
    assert any(r.levelname == "WARNING" for r in caplog.records)


def test_high_without_nr_and_without_style_has_no_style(settings, popen, run, importer, dng, caplog):
    developer = Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=FakeNR(False))
    configdir = developer.setup(0)

    with caplog.at_level("WARNING"):
        developer.develop(dng, None, "high", configdir)

    assert "--style" not in popen.calls[0][0]
    assert any(r.levelname == "WARNING" for r in caplog.records)


def test_high_without_setup_falls_back_with_warning(developer, popen, dng, tmp_path, caplog):
    with caplog.at_level("WARNING"):
        developer.develop(dng, "style", "high", tmp_path / "never_setup")

    assert style_arg(popen.calls[0][0]) == "style"
    assert any(r.levelname == "WARNING" for r in caplog.records)


def test_nr_availability_is_per_configdir(settings, popen, run, importer, dng):
    results = iter([True, False])
    developer = Developer(
        settings, popen=popen, run=run, import_styles=importer,
        add_nr_styles=lambda db_path, names: next(results),
    )
    first = developer.setup(0)
    second = developer.setup(1)

    developer.develop(dng, "style", "high", first)
    developer.develop(dng, "style", "high", second)

    assert style_arg(popen.calls[0][0]) == "style | NR"
    assert style_arg(popen.calls[1][0]) == "style"


def test_setup_again_updates_nr_availability(settings, popen, run, importer, dng):
    results = iter([False, True])
    developer = Developer(
        settings, popen=popen, run=run, import_styles=importer,
        add_nr_styles=lambda db_path, names: next(results),
    )
    configdir = developer.setup(0)
    developer.setup(0)

    developer.develop(dng, "style", "high", configdir)

    assert style_arg(popen.calls[0][0]) == "style | NR"


class FakeFilter:
    def __init__(self, error=None, final=None):
        self.calls = []
        self.error = error
        self.final = final
        self.final_existed = []

    def __call__(self, src, dst, *args, **kwargs):
        self.calls.append((src, dst, args, kwargs))
        if self.final is not None:
            self.final_existed.append(self.final.exists())
        if self.error:
            raise self.error
        Path(dst).write_bytes(b"filtered")


def make_fast(settings, popen, run, importer, nr, dng, filter_file, set_nice=None):
    return Developer(
        settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr,
        filter_file=filter_file, set_nice=set_nice or (lambda n: None),
    )


def test_setup_sets_nice_once(settings, popen, run, importer, nr):
    levels = []
    developer = Developer(
        settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr,
        filter_file=FakeFilter(), set_nice=levels.append,
    )
    developer.setup(0)
    assert levels == [10]


def test_setup_sets_nice_from_settings(settings, popen, run, importer, nr):
    levels = []
    changed = dataclasses.replace(settings, nice=3)
    Developer(
        changed, popen=popen, run=run, import_styles=importer, add_nr_styles=nr,
        filter_file=FakeFilter(), set_nice=levels.append,
    ).setup(0)
    assert levels == [3]


def test_fast_filters_partial_before_move(settings, popen, run, importer, nr, dng, tmp_path):
    final = settings.media / "JPEG" / "clip_0001.jpg"
    fake = FakeFilter(final=final)
    developer = make_fast(settings, popen, run, importer, nr, dng, fake)
    partial = developer.partial_dir / "clip_0001.jpg"
    popen.process = FakeProcess(0, create=partial)

    result = developer.develop(dng, "style", "fast", tmp_path)

    assert result == final
    assert len(fake.calls) == 1
    src, dst, args, kwargs = fake.calls[0]
    assert src == partial
    assert dst == partial
    assert fake.final_existed == [False]
    assert final.read_bytes() == b"filtered"
    assert not partial.exists()


def test_fast_passes_chroma_settings(settings, popen, run, importer, nr, dng, tmp_path):
    from post.settings import ChromaSettings

    changed = dataclasses.replace(settings, chroma=ChromaSettings(scale=2, radius=3, eps=12.5, quality=80))
    fake = FakeFilter()
    developer = make_fast(changed, popen, run, importer, nr, dng, fake)
    popen.process = FakeProcess(0, create=developer.partial_dir / "clip_0001.jpg")

    developer.develop(dng, "style", "fast", tmp_path)

    src, dst, args, kwargs = fake.calls[0]
    values = list(args) + [kwargs[k] for k in ("scale", "radius", "eps", "quality") if k in kwargs]
    assert values == [2, 3, 12.5, 80]


def test_fast_filter_error_keeps_unfiltered_jpeg(settings, popen, run, importer, nr, dng, tmp_path, caplog):
    fake = FakeFilter(error=RuntimeError("boom"))
    developer = make_fast(settings, popen, run, importer, nr, dng, fake)
    popen.process = FakeProcess(0, create=developer.partial_dir / "clip_0001.jpg")

    with caplog.at_level("WARNING"):
        result = developer.develop(dng, "style", "fast", tmp_path)

    final = settings.media / "JPEG" / "clip_0001.jpg"
    assert result == final
    assert final.read_bytes() == b"jpeg"
    assert not (developer.partial_dir / "clip_0001.jpg").exists()
    assert any(r.levelno == logging.WARNING for r in caplog.records)


@pytest.mark.parametrize("noise", ["off", "high"])
def test_other_noise_never_filters(settings, popen, run, importer, nr, dng, tmp_path, noise):
    fake = FakeFilter()
    developer = make_fast(settings, popen, run, importer, nr, dng, fake)
    popen.process = FakeProcess(0, create=developer.partial_dir / "clip_0001.jpg")

    result = developer.develop(dng, "style", noise, tmp_path)

    assert result is not None
    assert fake.calls == []


@pytest.mark.parametrize("code", [1, 2])
def test_fast_failed_darktable_never_filters(settings, popen, run, importer, nr, dng, tmp_path, code):
    fake = FakeFilter()
    developer = make_fast(settings, popen, run, importer, nr, dng, fake)
    popen.process = FakeProcess(code, create=developer.partial_dir / "clip_0001.jpg")

    assert developer.develop(dng, "style", "fast", tmp_path) is None
    assert fake.calls == []


def test_fast_missing_partial_never_filters(settings, popen, run, importer, nr, dng, tmp_path):
    fake = FakeFilter()
    developer = make_fast(settings, popen, run, importer, nr, dng, fake)
    popen.process = FakeProcess(0)

    assert developer.develop(dng, "style", "fast", tmp_path) is None
    assert fake.calls == []


def test_fast_popen_error_never_filters(settings, run, importer, nr, dng, tmp_path):
    fake = FakeFilter()
    developer = make_fast(settings, FakePopen(error=OSError("x")), run, importer, nr, dng, fake)
    assert developer.develop(dng, "style", "fast", tmp_path) is None
    assert fake.calls == []


def test_fast_command_is_plain_style(settings, popen, run, importer, nr, dng, tmp_path):
    developer = make_fast(settings, popen, run, importer, nr, dng, FakeFilter())
    configdir = developer.setup(0)

    developer.develop(dng, "style", "fast", configdir)

    partial = developer.partial_dir / "clip_0001.jpg"
    assert popen.calls[0][0] == developer.command(dng, partial, "style", configdir)
    assert style_arg(popen.calls[0][0]) == "style"


def test_default_set_nice_is_callable(settings, popen, run, importer, nr):
    developer = Developer(settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr)
    assert callable(developer.set_nice)


def test_command_has_no_nice_prefix(developer, dng, tmp_path):
    command = developer.command(dng, tmp_path / "p.jpg", "s", tmp_path)
    assert command[:4] == ["ionice", "-c", "3", "darktable-cli"]
    assert "nice" not in command
    assert "10" not in command


def test_setup_still_sets_nice_from_settings(settings, popen, run, importer, nr):
    levels = []
    developer = make_fast(settings, popen, run, importer, nr, None, FakeFilter(), set_nice=levels.append)
    developer.setup(0)
    assert levels == [settings.nice]


def noisy_jpeg(path):
    rng = np.random.default_rng(5)
    noisy = np.clip(np.full((96, 128, 3), 128.0) + rng.normal(0, 18, (96, 128, 3)), 0, 255).astype(np.uint8)
    Image.fromarray(noisy, "RGB").save(path, quality=95, subsampling=0)


def develop_with_jpeg(developer, popen, dng, tmp_path, source):
    partial = developer.partial_dir / "clip_0001.jpg"

    class Writer(FakeProcess):
        def wait(self):
            partial.write_bytes(source.read_bytes())
            return 0

    popen.process = Writer()
    return developer.develop(dng, "style", "fast", tmp_path)


def test_default_filter_filters_real_jpeg(settings, popen, run, importer, nr, dng, tmp_path):
    source = tmp_path / "input.jpg"
    noisy_jpeg(source)
    developer = Developer(
        settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr, set_nice=lambda n: None
    )
    result = develop_with_jpeg(developer, popen, dng, tmp_path, source)
    assert result.read_bytes() != source.read_bytes()
    assert chroma_noise(result) < chroma_noise(source) * 0.7


def test_import_developer_does_not_import_chroma_or_cv2():
    root = Path(__file__).resolve().parent.parent
    out = subprocess.run(
        [sys.executable, "-c", "import post.developer, sys; print('cv2' in sys.modules, 'post.chroma' in sys.modules)"],
        cwd=root, capture_output=True, text=True, check=True,
    )
    assert out.stdout.strip() == "False False"


def test_default_filter_import_error_keeps_unfiltered_jpeg(
    settings, popen, run, importer, nr, dng, tmp_path, caplog, monkeypatch
):
    source = tmp_path / "input.jpg"
    noisy_jpeg(source)
    developer = Developer(
        settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr, set_nice=lambda n: None
    )
    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "post.chroma" or (name == "post" and "chroma" in (fromlist or ())):
            raise ImportError("no cv2")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with caplog.at_level("WARNING"):
        result = develop_with_jpeg(developer, popen, dng, tmp_path, source)

    assert result == settings.media / "JPEG" / "clip_0001.jpg"
    assert result.read_bytes() == source.read_bytes()
    assert not (developer.partial_dir / "clip_0001.jpg").exists()
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def chroma_noise(path):
    with Image.open(path) as img:
        cc = np.asarray(img.convert("YCbCr")).astype(np.float64)[..., 1:]
    return cc.std()


def test_fast_real_filter_reduces_chroma_noise(settings, run, importer, nr, dng, tmp_path):
    rng = np.random.default_rng(5)
    base = np.full((96, 128, 3), 128.0)
    noisy = np.clip(base + rng.normal(0, 18, base.shape), 0, 255).astype(np.uint8)
    reference = tmp_path / "input.jpg"
    Image.fromarray(noisy, "RGB").save(reference, quality=95, subsampling=0)

    popen = FakePopen()
    developer = Developer(
        settings, popen=popen, run=run, import_styles=importer, add_nr_styles=nr,
        set_nice=lambda n: None,
    )
    partial = developer.partial_dir / "clip_0001.jpg"

    class Writer(FakeProcess):
        def wait(self):
            partial.write_bytes(reference.read_bytes())
            return 0

    popen.process = Writer()

    result = developer.develop(dng, "style", "fast", tmp_path)

    assert result == settings.media / "JPEG" / "clip_0001.jpg"
    assert result.exists()
    assert not partial.exists()
    with Image.open(result) as img:
        assert img.format == "JPEG"
        assert img.size == (128, 96)
    assert chroma_noise(result) < chroma_noise(reference) * 0.7
