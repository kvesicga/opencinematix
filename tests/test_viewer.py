import logging
import threading

import pytest
from PIL import Image

from ui.viewer import PhotoLibrary, Viewer

TIMEOUT = 2
SIZE = (64, 48)


class FakeSurface:
    size = SIZE

    def __init__(self, events):
        self.events = events
        self.images = []

    def show(self, image):
        self.images.append(image)
        self.events.append(("show", image.info.get("path"), image))

    def clear(self):
        self.events.append(("clear",))


class Loader:
    def __init__(self, block_first = False, fail_names = ()):
        self.calls = []
        self.fail_names = set(fail_names)
        self.gate = threading.Event()
        self.started = threading.Event()
        self.block_first = block_first
        if not block_first:
            self.gate.set()

    def __call__(self, path, size):
        self.calls.append(path.name)
        count = len(self.calls)
        self.started.set()
        if self.block_first and count == 1:
            self.gate.wait(TIMEOUT)
        if path.name in self.fail_names:
            raise OSError("corrupt")
        image = Image.new("RGB", (8, 6), (200, 200, 200))
        image.info["path"] = path.name
        return image


class Env:
    def __init__(self, folder, **loader_args):
        self.folder = folder
        self.events = []
        self.surface = FakeSurface(self.events)
        self.loader = Loader(**loader_args)
        self.library = PhotoLibrary(folder)
        self.viewer = Viewer(
            self.library,
            self.surface,
            lambda visible: self.events.append(("preview", visible)),
            self.loader,
        )

    def add(self, *names):
        for name in names:
            (self.folder / name).write_bytes(b"x")

    def remove(self, *names):
        for name in names:
            (self.folder / name).unlink()

    def idle(self):
        return self.viewer.wait_idle(TIMEOUT)

    def shown(self):
        return [e[1] for e in self.events if e[0] == "show"]

    def kinds(self):
        return [e[:2] if e[0] != "clear" else e for e in self.events if e[0] != "show"]


@pytest.fixture
def make(tmp_path):
    created = []

    def factory(names = (), **loader_args):
        env = Env(tmp_path, **loader_args)
        env.add(*names)
        created.append(env)
        return env

    yield factory
    for env in created:
        env.loader.gate.set()
        env.viewer.close()


def test_library_lists_jpgs_sorted(tmp_path):
    for name in ("b.jpg", "c.jpg", "a.jpg"):
        (tmp_path / name).write_bytes(b"x")
    assert PhotoLibrary(tmp_path).photos() == [tmp_path / "a.jpg", tmp_path / "b.jpg", tmp_path / "c.jpg"]


def test_library_accepts_str_folder(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"x")
    assert PhotoLibrary(str(tmp_path)).photos() == [tmp_path / "a.jpg"]


def test_library_returns_paths(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"x")
    photos = PhotoLibrary(tmp_path).photos()
    assert all(hasattr(p, "name") and p.parent == tmp_path for p in photos)


def test_library_ignores_other_extensions(tmp_path):
    for name in ("a.jpg", "a.dng", "notes.txt", "b.jpeg", "c.JPG", "d.jpg.tmp", "jpg"):
        (tmp_path / name).write_bytes(b"x")
    assert PhotoLibrary(tmp_path).photos() == [tmp_path / "a.jpg"]


def test_library_ignores_subfolders(tmp_path):
    (tmp_path / ".partial").mkdir()
    (tmp_path / ".partial" / "x.jpg").write_bytes(b"x")
    (tmp_path / "sub.jpg").mkdir()
    (tmp_path / "a.jpg").write_bytes(b"x")
    assert PhotoLibrary(tmp_path).photos() == [tmp_path / "a.jpg"]


def test_library_missing_folder_is_empty(tmp_path):
    assert PhotoLibrary(tmp_path / "missing").photos() == []


def test_library_empty_folder_is_empty(tmp_path):
    assert PhotoLibrary(tmp_path).photos() == []


def test_library_rereads_folder(tmp_path):
    library = PhotoLibrary(tmp_path)
    assert library.photos() == []
    (tmp_path / "a.jpg").write_bytes(b"x")
    assert library.photos() == [tmp_path / "a.jpg"]


def test_initially_inactive(make):
    env = make(["a.jpg"])
    assert env.viewer.active is False
    assert env.viewer.current is None
    assert env.events == []


def test_wait_idle_true_when_nothing_pending(make):
    env = make()
    assert env.viewer.wait_idle(TIMEOUT) is True


def test_enter_shows_newest_then_hides_preview(make):
    env = make(["a.jpg", "b.jpg", "c.jpg"])
    env.viewer.enter()
    assert env.idle()
    assert [e[:2] for e in env.events] == [("show", "c.jpg"), ("preview", False)]
    assert env.viewer.active is True
    assert env.viewer.current == env.folder / "c.jpg"


def test_enter_hides_preview_only_after_draw_completes(make):
    env = make(["a.jpg", "b.jpg"], block_first = True)
    env.viewer.enter()
    assert env.loader.started.wait(TIMEOUT)
    assert env.events == []
    env.loader.gate.set()
    assert env.idle()
    assert [e[:2] for e in env.events] == [("show", "b.jpg"), ("preview", False)]


def test_enter_passes_surface_size_to_loader(make):
    sizes = []

    def load(path, size):
        sizes.append(size)
        return Image.new("RGB", (4, 4))

    env = make(["a.jpg"])
    env.viewer.close()
    events = []
    surface = FakeSurface(events)
    viewer = Viewer(env.library, surface, lambda v: events.append(("preview", v)), load)
    try:
        viewer.enter()
        assert viewer.wait_idle(TIMEOUT)
    finally:
        viewer.close()
    assert sizes == [SIZE]


def test_enter_without_photos_shows_no_photos_screen(make):
    env = make()
    env.viewer.enter()
    assert env.idle()
    assert [e[0] for e in env.events] == ["show", "preview"]
    assert env.events[1] == ("preview", False)
    image = env.events[0][2]
    assert image.mode == "RGB"
    assert image.size == SIZE
    extrema = image.convert("L").getextrema()
    assert extrema[1] > 0
    assert env.viewer.current is None
    assert env.viewer.active is True
    assert env.loader.calls == []


def test_no_photos_screen_is_mostly_black(make):
    env = make()
    env.viewer.enter()
    assert env.idle()
    image = env.events[0][2].convert("L")
    lit = sum(1 for p in image.getdata() if p > 0)
    assert 0 < lit < image.size[0] * image.size[1] // 2


def no_photos_box(size):
    from ui.viewer import no_photos_image

    image = no_photos_image(size)
    assert image.mode == "RGB"
    assert image.size == size
    return image.convert("L").point(lambda p: 255 if p > 0 else 0).getbbox()


def test_no_photos_text_is_large_on_hd_surface():
    left, top, right, bottom = no_photos_box((1280, 720))

    assert bottom - top >= 50


def test_no_photos_text_is_horizontally_centred_on_hd_surface():
    left, top, right, bottom = no_photos_box((1280, 720))

    assert abs(left - (1280 - right)) <= 4


def test_no_photos_text_is_vertically_centred_on_hd_surface():
    left, top, right, bottom = no_photos_box((1280, 720))

    assert abs(top - (720 - bottom)) <= 6


def test_no_photos_text_fits_a_tiny_surface():
    box = no_photos_box((64, 32))

    assert box is not None


def test_enter_while_active_is_noop(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.enter()
    assert env.idle()
    count = len(env.events)
    env.viewer.enter()
    assert env.idle()
    assert len(env.events) == count
    assert env.viewer.active is True


def test_rotate_inactive_is_noop(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.rotate(-1)
    assert env.idle()
    assert env.events == []
    assert env.loader.calls == []
    assert env.viewer.current is None


def test_rotate_negative_goes_older(make):
    env = make(["a.jpg", "b.jpg", "c.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.rotate(-1)
    assert env.idle()
    assert env.shown() == ["c.jpg", "b.jpg"]
    assert env.viewer.current == env.folder / "b.jpg"


def test_rotate_positive_goes_newer(make):
    env = make(["a.jpg", "b.jpg", "c.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.rotate(-2)
    assert env.idle()
    env.viewer.rotate(1)
    assert env.idle()
    assert env.shown() == ["c.jpg", "a.jpg", "b.jpg"]
    assert env.viewer.current == env.folder / "b.jpg"


def test_rotate_multi_step_jumps_directly(make):
    env = make(["a.jpg", "b.jpg", "c.jpg", "d.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.rotate(-3)
    assert env.idle()
    assert env.shown() == ["d.jpg", "a.jpg"]


def test_rotate_clamps_at_oldest(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.rotate(-10)
    assert env.idle()
    assert env.viewer.current == env.folder / "a.jpg"
    assert env.shown() == ["b.jpg", "a.jpg"]


def test_rotate_at_oldest_does_not_redraw(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.enter()
    env.viewer.rotate(-1)
    assert env.idle()
    count = len(env.loader.calls)
    env.viewer.rotate(-1)
    assert env.idle()
    assert len(env.loader.calls) == count
    assert env.shown() == ["b.jpg", "a.jpg"]


def test_rotate_at_newest_does_not_redraw(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.rotate(1)
    env.viewer.rotate(5)
    assert env.idle()
    assert env.shown() == ["b.jpg"]
    assert env.viewer.current == env.folder / "b.jpg"


def test_rotate_zero_does_not_redraw(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.rotate(0)
    assert env.idle()
    assert env.shown() == ["b.jpg"]


def test_single_photo_rotate_does_nothing(make):
    env = make(["a.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.rotate(-1)
    env.viewer.rotate(1)
    assert env.idle()
    assert env.shown() == ["a.jpg"]


def test_new_photo_appears_while_active(make):
    env = make(["a.jpg", "b.jpg", "c.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.add("d.jpg")
    env.viewer.rotate(-1)
    assert env.idle()
    assert env.viewer.current == env.folder / "b.jpg"
    assert env.shown() == ["c.jpg", "b.jpg"]
    env.viewer.rotate(5)
    assert env.idle()
    assert env.viewer.current == env.folder / "d.jpg"
    assert env.shown() == ["c.jpg", "b.jpg", "d.jpg"]


def test_new_photo_after_current_keeps_current_at_zero_steps_end(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.add("c.jpg")
    env.viewer.rotate(1)
    assert env.idle()
    assert env.viewer.current == env.folder / "c.jpg"
    assert env.shown() == ["b.jpg", "c.jpg"]


def test_new_photo_older_than_current_keeps_selection_by_name(make):
    env = make(["b.jpg", "c.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.add("a.jpg")
    env.viewer.rotate(-1)
    assert env.idle()
    assert env.viewer.current == env.folder / "b.jpg"


def test_deleted_current_falls_back_to_next_newer(make):
    env = make(["a.jpg", "b.jpg", "c.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.rotate(-1)
    assert env.idle()
    env.remove("b.jpg")
    env.viewer.rotate(1)
    assert env.idle()
    assert env.viewer.current == env.folder / "c.jpg"
    assert env.shown()[-1] == "c.jpg"


def test_deleted_current_negative_step_goes_to_older(make):
    env = make(["a.jpg", "b.jpg", "c.jpg"])
    env.viewer.enter()
    env.viewer.rotate(-1)
    assert env.idle()
    env.remove("b.jpg")
    env.viewer.rotate(-1)
    assert env.idle()
    assert env.viewer.current == env.folder / "a.jpg"


def test_deleted_newest_current_clamps_to_last(make):
    env = make(["a.jpg", "b.jpg", "c.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.remove("c.jpg")
    env.viewer.rotate(1)
    assert env.idle()
    assert env.viewer.current == env.folder / "b.jpg"


def test_all_photos_deleted_shows_no_photos(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.remove("a.jpg", "b.jpg")
    env.viewer.rotate(-1)
    assert env.idle()
    assert env.viewer.current is None
    assert env.viewer.active is True
    last = env.events[-1]
    assert last[0] == "show"
    assert last[1] is None
    assert last[2].size == SIZE
    assert last[2].convert("L").getextrema()[1] > 0


def test_photos_appear_after_no_photos_screen(make):
    env = make()
    env.viewer.enter()
    assert env.idle()
    env.add("a.jpg")
    env.viewer.rotate(1)
    assert env.idle()
    assert env.viewer.current == env.folder / "a.jpg"
    assert env.shown()[-1] == "a.jpg"


def test_clockwise_turn_after_no_photos_selects_newest(make):
    env = make()
    env.viewer.enter()
    assert env.idle()
    env.add("a.jpg", "b.jpg", "c.jpg")
    env.viewer.rotate(1)
    assert env.idle()
    assert env.viewer.current == env.folder / "c.jpg"
    assert env.shown()[-1] == "c.jpg"


def test_counterclockwise_turn_after_no_photos_selects_oldest(make):
    env = make()
    env.viewer.enter()
    assert env.idle()
    env.add("a.jpg", "b.jpg", "c.jpg")
    env.viewer.rotate(-1)
    assert env.idle()
    assert env.viewer.current == env.folder / "a.jpg"
    assert env.shown()[-1] == "a.jpg"


def test_latest_request_wins(make):
    env = make(["a.jpg", "b.jpg", "c.jpg", "d.jpg", "e.jpg"], block_first = True)
    env.viewer.enter()
    assert env.loader.started.wait(TIMEOUT)
    env.viewer.rotate(-1)
    env.viewer.rotate(-1)
    env.viewer.rotate(-1)
    env.loader.gate.set()
    assert env.idle()
    shown = env.shown()
    assert shown[-1] == "b.jpg"
    assert "d.jpg" not in shown
    assert "c.jpg" not in shown
    assert len(shown) <= 2
    assert env.viewer.current == env.folder / "b.jpg"


def test_latest_request_wins_keeps_selection_across_pending_rotates(make):
    env = make(["a.jpg", "b.jpg", "c.jpg", "d.jpg"], block_first = True)
    env.viewer.enter()
    assert env.loader.started.wait(TIMEOUT)
    env.viewer.rotate(-1)
    env.viewer.rotate(-1)
    assert env.viewer.current == env.folder / "b.jpg"
    env.loader.gate.set()
    assert env.idle()
    assert env.shown()[-1] == "b.jpg"


def test_rotate_returns_while_load_blocks(make):
    env = make(["a.jpg", "b.jpg", "c.jpg"], block_first = True)
    env.viewer.enter()
    assert env.loader.started.wait(TIMEOUT)
    done = threading.Event()

    def call():
        env.viewer.rotate(-1)
        done.set()

    threading.Thread(target = call, daemon = True).start()
    assert done.wait(0.5)


def test_wait_idle_false_while_draw_blocked(make):
    env = make(["a.jpg"], block_first = True)
    env.viewer.enter()
    assert env.loader.started.wait(TIMEOUT)
    assert env.viewer.wait_idle(0.1) is False
    env.loader.gate.set()
    assert env.idle()


def test_leave_shows_preview_then_clears(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.events.clear()
    env.viewer.leave()
    assert env.idle()
    assert env.events == [("preview", True), ("clear",)]
    assert env.viewer.active is False
    assert env.viewer.current is None


def test_leave_while_inactive_is_noop(make):
    env = make(["a.jpg"])
    env.viewer.leave()
    assert env.idle()
    assert env.events == []
    assert env.viewer.active is False


def test_leave_twice_only_acts_once(make):
    env = make(["a.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.events.clear()
    env.viewer.leave()
    env.viewer.leave()
    assert env.idle()
    assert env.events == [("preview", True), ("clear",)]


def test_leave_drops_pending_draw(make):
    env = make(["a.jpg", "b.jpg", "c.jpg"], block_first = True)
    env.viewer.enter()
    assert env.loader.started.wait(TIMEOUT)
    env.viewer.rotate(-1)
    thread = threading.Thread(target = env.viewer.leave, daemon = True)
    thread.start()
    env.loader.gate.set()
    thread.join(TIMEOUT)
    assert not thread.is_alive()
    assert env.idle()
    assert env.viewer.active is False
    assert env.events[-1] == ("clear",)
    clear_at = env.events.index(("clear",))
    assert [e for e in env.events[clear_at:] if e[0] == "show"] == []
    assert ("preview", True) in env.events
    assert env.events.index(("preview", True)) < clear_at
    assert [e for e in env.events if e[0] == "preview"][-1] == ("preview", True)
    assert "b.jpg" not in env.shown()


def test_nothing_drawn_after_leave(make):
    env = make(["a.jpg", "b.jpg", "c.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.leave()
    env.viewer.rotate(-1)
    assert env.idle()
    assert env.events[-1] == ("clear",)
    assert env.shown() == ["c.jpg"]


def test_enter_again_after_leave(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.rotate(-1)
    assert env.idle()
    env.viewer.leave()
    env.events.clear()
    env.viewer.enter()
    assert env.idle()
    assert [e[:2] for e in env.events] == [("show", "b.jpg"), ("preview", False)]
    assert env.viewer.current == env.folder / "b.jpg"


def test_toggle_enters_then_leaves(make):
    env = make(["a.jpg"])
    env.viewer.toggle()
    assert env.idle()
    assert env.viewer.active is True
    assert [e[:2] for e in env.events] == [("show", "a.jpg"), ("preview", False)]
    env.viewer.toggle()
    assert env.idle()
    assert env.viewer.active is False
    assert env.events[-2:] == [("preview", True), ("clear",)]


def test_corrupt_photo_shows_black_and_stays_usable(make, caplog):
    env = make(["a.jpg", "b.jpg", "c.jpg"], fail_names = ["b.jpg"])
    env.viewer.enter()
    assert env.idle()
    with caplog.at_level(logging.ERROR):
        env.viewer.rotate(-1)
        assert env.idle()
    image = env.events[-1][2]
    assert env.events[-1][0] == "show"
    assert image.mode == "RGB"
    assert image.size == SIZE
    assert image.getextrema() == ((0, 0), (0, 0), (0, 0))
    assert [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert env.viewer.active is True
    env.viewer.rotate(-1)
    assert env.idle()
    assert env.shown()[-1] == "a.jpg"
    assert env.viewer.current == env.folder / "a.jpg"


def test_corrupt_newest_on_enter_still_hides_preview(make):
    env = make(["a.jpg"], fail_names = ["a.jpg"])
    env.viewer.enter()
    assert env.idle()
    assert env.events[0][0] == "show"
    assert env.events[0][2].getextrema() == ((0, 0), (0, 0), (0, 0))
    assert env.events[1] == ("preview", False)
    assert env.viewer.active is True


def test_close_while_inactive_does_nothing_visible(make):
    env = make(["a.jpg"])
    env.viewer.close()
    assert env.events == []


def test_close_while_active_restores_preview_and_clears(make):
    env = make(["a.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.events.clear()
    env.viewer.close()
    assert env.events == [("preview", True), ("clear",)]
    assert env.viewer.active is False


def test_close_is_idempotent(make):
    env = make(["a.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.events.clear()
    env.viewer.close()
    env.viewer.close()
    assert env.events == [("preview", True), ("clear",)]


def test_close_stops_worker(make):
    before = set(threading.enumerate())
    env = make(["a.jpg"])
    env.viewer.enter()
    assert env.idle()
    workers = set(threading.enumerate()) - before
    assert workers
    env.viewer.close()
    for worker in workers:
        worker.join(TIMEOUT)
        assert not worker.is_alive()


def test_worker_is_daemon_thread(make):
    before = set(threading.enumerate())
    env = make(["a.jpg"])
    env.viewer.enter()
    assert env.idle()
    new = set(threading.enumerate()) - before
    assert new
    assert all(t.daemon for t in new)


def test_operations_after_close_are_noops(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.close()
    env.viewer.enter()
    env.viewer.rotate(-1)
    env.viewer.toggle()
    env.viewer.wait_idle(0.2)
    assert env.events == []
    assert env.loader.calls == []
    assert env.viewer.active is False


def test_rotate_after_close_while_was_active_is_noop(make):
    env = make(["a.jpg", "b.jpg"])
    env.viewer.enter()
    assert env.idle()
    env.viewer.close()
    env.events.clear()
    env.viewer.rotate(-1)
    env.viewer.toggle()
    env.viewer.wait_idle(0.2)
    assert env.events == []


def test_default_loader_decodes_real_jpeg(tmp_path):
    Image.new("RGB", (32, 24), (255, 0, 0)).save(tmp_path / "a.jpg")
    events = []
    surface = FakeSurface(events)
    viewer = Viewer(PhotoLibrary(tmp_path), surface, lambda v: events.append(("preview", v)))
    try:
        viewer.enter()
        assert viewer.wait_idle(TIMEOUT)
    finally:
        viewer.close()
    assert [e[0] for e in events[:2]] == ["show", "preview"]
    assert surface.images[0].mode == "RGB"
    assert surface.images[0].getbbox() is not None


def test_default_loader_converts_non_rgb_jpeg(tmp_path):
    Image.new("L", (32, 24), 128).save(tmp_path / "a.jpg")
    events = []
    surface = FakeSurface(events)
    viewer = Viewer(PhotoLibrary(tmp_path), surface, lambda v: events.append(("preview", v)))
    try:
        viewer.enter()
        assert viewer.wait_idle(TIMEOUT)
    finally:
        viewer.close()
    assert surface.images[0].mode == "RGB"


def test_default_loader_survives_garbage_file(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"not a jpeg")
    events = []
    surface = FakeSurface(events)
    viewer = Viewer(PhotoLibrary(tmp_path), surface, lambda v: events.append(("preview", v)))
    try:
        viewer.enter()
        assert viewer.wait_idle(TIMEOUT)
        assert viewer.active is True
    finally:
        viewer.close()
    assert surface.images[0].size == SIZE
    assert surface.images[0].getextrema() == ((0, 0), (0, 0), (0, 0))


def make_failing_preview_viewer(folder, failures):
    events = []
    calls = []

    def preview(visible):
        calls.append(visible)
        if failures:
            failures.pop(0)
            raise RuntimeError("preview broke")

    viewer = Viewer(PhotoLibrary(folder), FakeSurface(events), preview, Loader())
    return viewer, calls


def test_preview_hide_failure_on_enter_is_logged_and_viewer_stays_active(tmp_path, caplog):
    (tmp_path / "a.jpg").write_bytes(b"x")
    viewer, calls = make_failing_preview_viewer(tmp_path, [True])
    try:
        with caplog.at_level(logging.ERROR):
            viewer.enter()
            assert viewer.wait_idle(TIMEOUT)
        assert viewer.active is True
        assert calls == [False]
        assert [r for r in caplog.records if r.levelno >= logging.ERROR]
    finally:
        viewer.close()


def test_preview_hide_is_retried_on_next_draw_after_failure(tmp_path):
    for name in ("a.jpg", "b.jpg"):
        (tmp_path / name).write_bytes(b"x")
    viewer, calls = make_failing_preview_viewer(tmp_path, [True])
    try:
        viewer.enter()
        assert viewer.wait_idle(TIMEOUT)
        viewer.rotate(-1)
        assert viewer.wait_idle(TIMEOUT)
        assert calls == [False, False]
    finally:
        viewer.close()


def test_preview_hide_is_not_repeated_after_success(tmp_path):
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        (tmp_path / name).write_bytes(b"x")
    viewer, calls = make_failing_preview_viewer(tmp_path, [True])
    try:
        viewer.enter()
        assert viewer.wait_idle(TIMEOUT)
        viewer.rotate(-1)
        assert viewer.wait_idle(TIMEOUT)
        viewer.rotate(-1)
        assert viewer.wait_idle(TIMEOUT)
        assert calls == [False, False]
    finally:
        viewer.close()
