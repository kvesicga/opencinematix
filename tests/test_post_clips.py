import shutil
import threading
import time

import pytest

from post.clips import ClipFinder, parse_folder

STAMP = "26-12-16_210719"
BASE = time.mktime(time.strptime(STAMP, "%y-%m-%d_%H%M%S"))


def stamp(offset):
    return time.strftime("%y-%m-%d_%H%M%S", time.localtime(BASE + offset))


def folder_name(offset = 0, frame = 0, clip = 0, cam = "cam0"):
    return f"CINEPI_{stamp(offset)}_F{frame:02d}_C{clip:05d}_{cam}"


def make_clip(media, offset = 0, frame = 0, size = 100, dngs = None, clip = 0):
    name = folder_name(offset, frame, clip)
    path = media / name
    path.mkdir()
    for dng in dngs if dngs is not None else [f"{name}_000000001.dng"]:
        (path / dng).write_bytes(b"x" * size)
    return path


class World:
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []
        self.events = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        due = [e for e in self.events if e[0] <= self.now]
        self.events = [e for e in self.events if e[0] > self.now]
        for _, action in sorted(due, key = lambda e: e[0]):
            action()

    def at(self, delay, action):
        self.events.append((self.now + delay, action))


@pytest.fixture
def world():
    return World()


@pytest.fixture
def media(tmp_path):
    path = tmp_path / "media"
    path.mkdir()
    return path


def finder(media, world, timeout = 30.0, poll = 0.2):
    return ClipFinder(media, timeout = timeout, poll = poll,
                      clock = world.clock, sleep = world.sleep)


def test_parse_valid_name():
    result = parse_folder(folder_name(0, clip = 9))
    assert result == (BASE, 9)


def test_parse_returns_seconds_and_clip_types():
    seconds, clip = parse_folder(folder_name(5, clip = 12))
    assert seconds == BASE + 5
    assert isinstance(clip, int)
    assert clip == 12


def test_parse_ignores_frame_and_other_camera():
    assert parse_folder(folder_name(0, 3, clip = 7, cam = "cam1")) == (BASE, 7)


def test_parse_real_hardware_names():
    first = parse_folder("CINEPI_26-12-16_214114_F14_C00005_cam0")
    second = parse_folder("CINEPI_26-12-16_214114_F00_C00006_cam0")
    assert first == (second[0], 5)
    assert second[1] == 6
    assert first < second


@pytest.mark.parametrize("name", [
    "JPEG",
    "CINEPI_bad",
    "",
    f"CINEPI_{STAMP}_F09_C00000_cam0.partial",
    f".CINEPI_{STAMP}_F09_C00000_cam0",
    f"CINEPI_{STAMP}_F09_C00000",
    f"CINEPI_{STAMP}_C00000_cam0",
    f"CINEPI_{STAMP}_F09_C00000_cam0_000000001.dng",
    f"cinepi_{STAMP}_F09_C00000_cam0",
    "CINEPI_26-12-16_21071_F09_C00000_cam0",
    "CINEPI_26-12-16_210719_FXX_C00000_cam0",
])
def test_parse_rejects_invalid_names(name):
    assert parse_folder(name) is None


def test_find_picks_folder_in_window(media, world):
    clip = make_clip(media, 0)
    result = finder(media, world).find(BASE + 0.3, BASE + 0.8)
    assert result == clip / f"{clip.name}_000000001.dng"


def test_find_accepts_window_edges(media, world):
    early = make_clip(media, -1)
    late = make_clip(media, 2)
    f = finder(media, world)
    first = f.find(BASE + 0.3, BASE + 0.8)
    second = f.find(BASE + 0.3, BASE + 0.8)
    assert first.parent == early
    assert second.parent == late


def test_find_ignores_folders_outside_window(media, world):
    make_clip(media, -2)
    make_clip(media, 3)
    inside = make_clip(media, 0, clip = 4)
    result = finder(media, world).find(BASE + 0.3, BASE + 0.8)
    assert result.parent == inside


def test_find_ignores_video_folder_three_seconds_later(media, world):
    photo = make_clip(media, 0)
    make_clip(media, 3)
    f = finder(media, world)
    assert f.find(BASE, BASE + 0.5).parent == photo
    assert f.find(BASE, BASE + 0.5, ) is None


def test_find_none_when_only_outside_window(media, world):
    make_clip(media, -2)
    make_clip(media, 3)
    assert finder(media, world, timeout = 2).find(BASE + 0.3, BASE + 0.8) is None


def test_find_picks_earliest_by_seconds(media, world):
    make_clip(media, 1)
    earlier = make_clip(media, 0)
    result = finder(media, world).find(BASE, BASE + 1)
    assert result.parent == earlier


def test_find_picks_earliest_by_clip_within_second(media, world):
    make_clip(media, 0, frame = 1, clip = 12)
    earlier = make_clip(media, 0, frame = 9, clip = 3)
    make_clip(media, 0, frame = 0, clip = 20)
    result = finder(media, world).find(BASE, BASE + 0.5)
    assert result.parent == earlier


def test_clip_ordering_is_numeric(media, world):
    make_clip(media, 0, frame = 0, clip = 10)
    earlier = make_clip(media, 0, frame = 5, clip = 9)
    result = finder(media, world).find(BASE, BASE + 0.5)
    assert result.parent == earlier


def test_find_ignores_frame_when_ordering(media, world):
    later = make_clip(media, 0, frame = 0, clip = 6)
    earlier = make_clip(media, 0, frame = 14, clip = 5)
    f = finder(media, world)
    assert f.find(BASE, BASE + 0.5).parent == earlier
    assert f.find(BASE, BASE + 0.5).parent == later


def test_find_orders_real_hardware_folders_by_clip(media, world):
    first = media / "CINEPI_26-12-16_214114_F14_C00005_cam0"
    second = media / "CINEPI_26-12-16_214114_F00_C00006_cam0"
    for path in (second, first):
        path.mkdir()
        (path / f"{path.name}_000000001.dng").write_bytes(b"x" * 100)
    start = time.mktime(time.strptime("26-12-16_214114", "%y-%m-%d_%H%M%S"))
    f = finder(media, world)
    assert f.find(start, start + 0.5).parent == first
    assert f.find(start, start + 0.5).parent == second


def test_earlier_second_wins_over_lower_clip_number(media, world):
    make_clip(media, 1, frame = 0, clip = 1)
    earlier = make_clip(media, 0, frame = 14, clip = 99)
    result = finder(media, world).find(BASE, BASE + 1)
    assert result.parent == earlier


def test_second_find_gets_next_folder_in_same_second(media, world):
    first_clip = make_clip(media, 0, frame = 20, clip = 2)
    second_clip = make_clip(media, 0, frame = 1, clip = 8)
    f = finder(media, world)
    first = f.find(BASE, BASE + 0.4)
    second = f.find(BASE + 0.5, BASE + 0.9)
    assert first.parent == first_clip
    assert second.parent == second_clip


def test_claimed_folder_is_not_returned_again(media, world):
    make_clip(media, 0)
    f = finder(media, world, timeout = 2)
    assert f.find(BASE, BASE + 0.5) is not None
    assert f.find(BASE, BASE + 0.5) is None


def test_claimed_folder_removed_from_disk_is_dropped(media, world):
    clip = make_clip(media, 0)
    f = finder(media, world, timeout = 2)
    assert f.find(BASE, BASE + 0.5) is not None
    assert clip in f._claimed
    shutil.rmtree(clip)
    assert f.find(BASE + 10, BASE + 10.5) is None
    assert f._claimed == set()


def test_claimed_existing_recent_folder_is_kept(media, world):
    clip = make_clip(media, 0)
    f = finder(media, world, timeout = 2)
    assert f.find(BASE, BASE + 0.5) is not None
    assert f.find(BASE + 10, BASE + 10.5) is None
    assert f._claimed == {clip}


def test_claimed_folder_older_than_one_hour_is_dropped(media, world):
    clip = make_clip(media, 0)
    f = finder(media, world, timeout = 2)
    assert f.find(BASE, BASE + 0.5) is not None
    assert f.find(BASE + 4000, BASE + 4000.5) is None
    assert clip.exists()
    assert f._claimed == set()


def test_claimed_folder_within_one_hour_is_kept(media, world):
    clip = make_clip(media, 0)
    f = finder(media, world, timeout = 2)
    assert f.find(BASE, BASE + 0.5) is not None
    assert f.find(BASE + 3000, BASE + 3000.5) is None
    assert f._claimed == {clip}


def test_old_and_missing_claims_dropped_while_recent_stays(media, world):
    old = make_clip(media, 0)
    f = finder(media, world, timeout = 2)
    assert f.find(BASE, BASE + 0.5) is not None
    gone = make_clip(media, 5000)
    assert f.find(BASE + 5000, BASE + 5000.5) is not None
    shutil.rmtree(gone)
    recent = make_clip(media, 5010)
    assert f.find(BASE + 5010, BASE + 5010.5) is not None
    assert f._claimed == {recent}
    assert old.exists()


def test_new_finder_does_not_share_claims(media, world):
    clip = make_clip(media, 0)
    assert finder(media, world).find(BASE, BASE + 0.5).parent == clip
    assert finder(media, world).find(BASE, BASE + 0.5).parent == clip


def test_folder_without_dng_is_claimed_after_timeout(media, world):
    empty = make_clip(media, 0, frame = 9, clip = 1, dngs = [])
    later = make_clip(media, 0, frame = 0, clip = 5)
    f = finder(media, world, timeout = 2)
    assert f.find(BASE, BASE + 0.5) is None
    assert empty.exists()
    assert f.find(BASE, BASE + 0.5).parent == later


def test_ignores_non_cinepi_entries_and_files(media, world):
    (media / "JPEG").mkdir()
    (media / f"CINEPI_{STAMP}_F00_C00000_cam0.partial").mkdir()
    (media / "CINEPI_bad").mkdir()
    (media / "notes.txt").write_text("x")
    (media / folder_name(0, 1)).write_bytes(b"file, not a folder")
    clip = make_clip(media, 0, clip = 6)
    result = finder(media, world).find(BASE, BASE + 0.5)
    assert result.parent == clip


def test_growing_dng_waits_until_size_is_stable(media, world):
    clip = make_clip(media, 0, size = 10)
    dng = next(clip.glob("*.dng"))

    def grow(size):
        return lambda: dng.write_bytes(b"x" * size)

    world.at(0.2, grow(20))
    world.at(0.4, grow(30))
    result = finder(media, world).find(BASE, BASE + 0.5)
    assert result == dng
    assert dng.stat().st_size == 30
    assert len(world.sleeps) >= 3


def test_ready_dng_polls_with_configured_interval(media, world):
    make_clip(media, 0)
    assert finder(media, world, poll = 0.5).find(BASE, BASE + 0.5) is not None
    assert world.sleeps
    assert all(s == 0.5 for s in world.sleeps)


def test_stable_dng_needs_two_polls(media, world):
    make_clip(media, 0)
    finder(media, world).find(BASE, BASE + 0.5)
    assert len(world.sleeps) >= 1


def test_zero_size_dng_is_not_ready(media, world):
    make_clip(media, 0, size = 0)
    assert finder(media, world, timeout = 3).find(BASE, BASE + 0.5) is None


def test_zero_size_dng_becomes_ready_when_written(media, world):
    clip = make_clip(media, 0, size = 0)
    dng = next(clip.glob("*.dng"))
    world.at(1.0, lambda: dng.write_bytes(b"x" * 50))
    result = finder(media, world).find(BASE, BASE + 0.5)
    assert result == dng
    assert world.now >= 1000.0 + 1.0


def test_folder_appearing_after_some_polls(media, world):
    created = []

    def appear():
        created.append(make_clip(media, 0))

    world.at(1.0, appear)
    result = finder(media, world).find(BASE, BASE + 0.5)
    assert created
    assert result.parent == created[0]


def test_folder_with_dng_appearing_later(media, world):
    clip = make_clip(media, 0, dngs = [])
    dng = clip / f"{clip.name}_000000001.dng"
    world.at(1.0, lambda: dng.write_bytes(b"x" * 40))
    assert finder(media, world).find(BASE, BASE + 0.5) == dng


def test_timeout_without_folder_returns_none(media, world):
    start = world.now
    result = finder(media, world, timeout = 5).find(BASE, BASE + 0.5)
    assert result is None
    assert world.now >= start + 5
    assert world.now < start + 5 + 1


def test_timeout_with_folder_but_no_dng_returns_none(media, world):
    make_clip(media, 0, dngs = [])
    start = world.now
    result = finder(media, world, timeout = 5).find(BASE, BASE + 0.5)
    assert result is None
    assert world.now >= start + 5


def test_timeout_logs_warning(media, world, caplog):
    with caplog.at_level("WARNING"):
        finder(media, world, timeout = 1).find(BASE, BASE + 0.5)
    assert any(r.levelname == "WARNING" for r in caplog.records)


def test_timeout_counts_from_first_call(media, world):
    f = finder(media, world, timeout = 5)
    world.now += 100
    start = world.now
    assert f.find(BASE, BASE + 0.5) is None
    assert start + 5 <= world.now < start + 6


def test_multiple_dngs_first_by_name(media, world):
    name = folder_name(0)
    clip = make_clip(media, 0, dngs = [
        f"{name}_000000003.dng",
        f"{name}_000000001.dng",
        f"{name}_000000002.dng",
    ])
    result = finder(media, world).find(BASE, BASE + 0.5)
    assert result == clip / f"{name}_000000001.dng"


def test_non_dng_files_are_not_picked(media, world):
    name = folder_name(0)
    clip = make_clip(media, 0, dngs = [f"{name}_000000002.dng"])
    (clip / f"{name}_000000001.txt").write_text("x")
    (clip / "a.json").write_text("x")
    result = finder(media, world).find(BASE, BASE + 0.5)
    assert result == clip / f"{name}_000000002.dng"


def test_result_is_path_object(media, world):
    make_clip(media, 0)
    result = finder(media, world).find(BASE, BASE + 0.5)
    assert hasattr(result, "stat")
    assert result.suffix == ".dng"


def test_concurrent_finds_get_distinct_folders(media):
    for round_number in range(20):
        sub = media / f"round{round_number}"
        sub.mkdir()
        make_clip(sub, 0, frame = 5, clip = 1)
        make_clip(sub, 0, frame = 0, clip = 2)
        f = ClipFinder(sub, timeout = 5, poll = 0.0,
                       clock = lambda: 0.0, sleep = lambda s: time.sleep(0))
        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def run():
            barrier.wait()
            found = f.find(BASE, BASE + 0.5)
            with lock:
                results.append(found)

        threads = [threading.Thread(target = run) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout = 10)
        assert len(results) == 2
        assert all(r is not None for r in results)
        assert results[0].parent != results[1].parent
