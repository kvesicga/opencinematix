import logging
import os
import shutil
import subprocess
import threading

from post import styles as styles_module

logger = logging.getLogger(__name__)


def default_set_nice(level):
    os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), level)


def default_filter_file(*args):
    from post import chroma
    return chroma.filter_file(*args)


class Developer:
    def __init__(self, settings, popen = subprocess.Popen, run = subprocess.run, import_styles = styles_module.import_styles,
                 filter_file = None, set_nice = default_set_nice):
        self.settings = settings
        self.popen = popen
        self.run = run
        self.import_styles = import_styles
        self.filter_file = filter_file or default_filter_file
        self.set_nice = set_nice

    @property
    def output_dir(self):
        return self.settings.media / self.settings.output

    @property
    def partial_dir(self):
        return self.output_dir / ".partial"

    def clear_partial(self):
        shutil.rmtree(self.partial_dir, ignore_errors = True)
        self.partial_dir.mkdir(parents = True, exist_ok = True)

    def output_path(self, dng):
        return self.output_dir / f"{dng.parent.name}.jpg"

    def command(self, dng, partial, style, configdir):
        s = self.settings
        return (
            ["ionice", "-c", "3", s.darktable, str(dng), str(partial)]
            + (["--style", style] if style else [])
            + ["--core", "--configdir", str(configdir), "--library", ":memory:",
               "--conf", f"plugins/darkroom/workflow={s.workflow}"]
        )

    def setup(self, worker):
        try:
            self.set_nice(self.settings.nice)
        except OSError as error:
            logger.warning("could not set nice level: %s", error)
        configdir = self.settings.configdir / f"w{worker}"
        configdir.mkdir(parents = True, exist_ok = True)
        marker = configdir / ".ready"
        if not marker.exists():
            shutil.rmtree(configdir, ignore_errors = True)
            configdir.mkdir(parents = True, exist_ok = True)
            try:
                self.run(
                    [self.settings.darktable, "/nonexistent.dng", str(configdir / "init.jpg"),
                     "--core", "--configdir", str(configdir), "--library", ":memory:"],
                    stdout = subprocess.DEVNULL,
                    stderr = subprocess.DEVNULL,
                    timeout = 60,
                )
            except subprocess.TimeoutExpired:
                logger.warning("darktable init timed out for worker %s", worker)
                raise
            marker.touch()
        self.import_styles(configdir / "data.db", sorted(self.settings.styles.rglob("*.dtstyle")))
        return configdir

    def develop(self, dng, style, noise_filter, configdir, on_start = None):
        final = self.output_path(dng)
        partial = self.partial_dir / final.name
        self.partial_dir.mkdir(parents = True, exist_ok = True)
        partial.unlink(missing_ok = True)
        try:
            process = self.popen(
                self.command(dng, partial, style, configdir),
                stdout = subprocess.DEVNULL,
                stderr = subprocess.DEVNULL,
                start_new_session = True,
            )
        except OSError as error:
            logger.warning("could not start %s: %s", self.settings.darktable, error)
            return None
        if on_start is not None:
            on_start(process)
        returncode = process.wait()
        if returncode == 0 and partial.exists():
            if noise_filter:
                c = self.settings.chroma
                try:
                    self.filter_file(partial, partial, c.scale, c.radius, c.eps, c.quality)
                except Exception as error:
                    logger.warning("chroma filter failed for %s: %s", dng, error)
            os.replace(partial, final)
            return final
        logger.warning("development of %s failed (code %s)", dng, returncode)
        partial.unlink(missing_ok = True)
        return None
