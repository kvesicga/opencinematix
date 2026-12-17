import logging

import pytest
from PIL import Image

from core.hal import capabilities as caps

WIDTH = 8
HEIGHT = 4
PAD = 4
JUNK = b"\xab"


def make_fb(tmp_path, width = WIDTH, height = HEIGHT, bpp = 16, pad = PAD, junk = True):
    sysfs = tmp_path / "fb0"
    sysfs.mkdir()
    stride = width * bpp // 8 + pad
    (sysfs / "virtual_size").write_text(f"{width},{height}\n")
    (sysfs / "bits_per_pixel").write_text(f"{bpp}\n")
    (sysfs / "stride").write_text(f"{stride}\n")
    device = tmp_path / "fb0.dev"
    device.write_bytes(JUNK * (stride * height) if junk else b"")
    return device, sysfs, stride


@pytest.fixture
def make_driver(tmp_path):
    def build(**kwargs):
        from core.hal.drivers.framebuffer import Framebuffer

        device, sysfs, stride = make_fb(tmp_path, **kwargs)
        driver = Framebuffer(device = str(device), sysfs = str(sysfs))
        return driver, device, stride

    return build


def rows(device, stride, height = HEIGHT):
    data = device.read_bytes()
    return [data[y * stride:(y + 1) * stride] for y in range(height)]


def pixels16(row, width = WIDTH):
    return [row[x * 2:x * 2 + 2] for x in range(width)]


def test_is_an_image_surface(make_driver):
    driver, _, _ = make_driver()

    assert isinstance(driver, caps.ImageSurface)


def test_image_surface_is_abstract():
    with pytest.raises(TypeError):
        caps.ImageSurface()


def test_size_comes_from_virtual_size(make_driver):
    driver, _, _ = make_driver(width = 8, height = 4)

    assert driver.size == (8, 4)


def test_size_is_read_only(make_driver):
    driver, _, _ = make_driver()

    with pytest.raises(AttributeError):
        driver.size = (1, 1)


def test_geometry_is_read_at_construction(make_driver, tmp_path):
    driver, _, _ = make_driver()
    (tmp_path / "fb0" / "virtual_size").write_text("99,99\n")

    assert driver.size == (WIDTH, HEIGHT)


@pytest.mark.parametrize("bpp", [8, 24])
def test_unsupported_bits_per_pixel_raises_value_error(make_driver, bpp):
    with pytest.raises(ValueError):
        make_driver(bpp = bpp, pad = 0)


def test_show_overwrites_the_whole_device_and_keeps_its_length(make_driver):
    driver, device, stride = make_driver()

    driver.show(Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255)))

    data = device.read_bytes()
    assert len(data) == stride * HEIGHT
    assert JUNK not in data


def test_show_works_on_an_empty_device_file(make_driver):
    driver, device, stride = make_driver(junk = False)

    driver.show(Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255)))

    assert len(device.read_bytes()) == stride * HEIGHT


def test_row_padding_is_zero(make_driver):
    driver, device, stride = make_driver()

    driver.show(Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255)))

    for row in rows(device, stride):
        assert row[WIDTH * 2:] == b"\x00" * PAD


@pytest.mark.parametrize(
    "colour, expected",
    [
        ((255, 0, 0), b"\x00\xf8"),
        ((0, 255, 0), b"\xe0\x07"),
        ((0, 0, 255), b"\x1f\x00"),
        ((255, 255, 255), b"\xff\xff"),
        ((0, 0, 0), b"\x00\x00"),
    ],
)
def test_16_bit_is_rgb565_little_endian(make_driver, colour, expected):
    driver, device, stride = make_driver(bpp = 16)

    driver.show(Image.new("RGB", (WIDTH, HEIGHT), colour))

    for row in rows(device, stride):
        assert pixels16(row) == [expected] * WIDTH


@pytest.mark.parametrize(
    "colour, expected",
    [
        ((255, 0, 0), b"\x00\x00\xff"),
        ((0, 255, 0), b"\x00\xff\x00"),
        ((0, 0, 255), b"\xff\x00\x00"),
        ((255, 255, 255), b"\xff\xff\xff"),
        ((0, 0, 0), b"\x00\x00\x00"),
    ],
)
def test_32_bit_is_bgr_with_a_spare_byte(make_driver, colour, expected):
    driver, device, stride = make_driver(bpp = 32)

    driver.show(Image.new("RGB", (WIDTH, HEIGHT), colour))

    for row in rows(device, stride):
        for x in range(WIDTH):
            assert row[x * 4:x * 4 + 3] == expected


def test_32_bit_row_padding_is_zero(make_driver):
    driver, device, stride = make_driver(bpp = 32)

    driver.show(Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255)))

    for row in rows(device, stride):
        assert row[WIDTH * 4:] == b"\x00" * PAD


def test_wide_image_is_letterboxed(make_driver):
    driver, device, stride = make_driver()

    driver.show(Image.new("RGB", (16, 4), (255, 255, 255)))

    got = rows(device, stride)
    black = [b"\x00\x00"] * WIDTH
    white = [b"\xff\xff"] * WIDTH
    assert [pixels16(row) for row in got] == [black, white, white, black]


def test_tall_image_is_pillarboxed(make_driver):
    driver, device, stride = make_driver()

    driver.show(Image.new("RGB", (2, 4), (255, 255, 255)))

    expected = [b"\x00\x00"] * 3 + [b"\xff\xff"] * 2 + [b"\x00\x00"] * 3
    for row in rows(device, stride):
        assert pixels16(row) == expected


def test_small_image_is_scaled_up_to_fit(make_driver):
    driver, device, stride = make_driver()

    driver.show(Image.new("RGB", (4, 1), (255, 255, 255)))

    black = [b"\x00\x00"] * WIDTH
    white = [b"\xff\xff"] * WIDTH
    assert [pixels16(row) for row in rows(device, stride)] == [black, white, white, black]


def test_letterbox_in_32_bit(make_driver):
    driver, device, stride = make_driver(bpp = 32)

    driver.show(Image.new("RGB", (16, 4), (255, 0, 0)))

    got = rows(device, stride)
    for y, colour in enumerate([b"\x00\x00\x00", b"\x00\x00\xff", b"\x00\x00\xff", b"\x00\x00\x00"]):
        for x in range(WIDTH):
            assert got[y][x * 4:x * 4 + 3] == colour


def test_black_background_replaces_earlier_content(make_driver):
    driver, device, stride = make_driver()
    driver.show(Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255)))

    driver.show(Image.new("RGB", (16, 4), (0, 0, 255)))

    got = rows(device, stride)
    assert pixels16(got[0]) == [b"\x00\x00"] * WIDTH
    assert pixels16(got[3]) == [b"\x00\x00"] * WIDTH
    assert pixels16(got[1]) == [b"\x1f\x00"] * WIDTH


@pytest.mark.parametrize("mode", ["L", "RGBA", "1", "P"])
def test_other_image_modes_are_accepted(make_driver, mode):
    driver, device, stride = make_driver()

    driver.show(Image.new(mode, (WIDTH, HEIGHT), 1))

    assert len(device.read_bytes()) == stride * HEIGHT


def test_grey_image_gives_equal_channels(make_driver):
    driver, device, stride = make_driver(bpp = 32)

    driver.show(Image.new("L", (WIDTH, HEIGHT), 255))

    assert rows(device, stride)[0][:3] == b"\xff\xff\xff"


def test_show_does_not_modify_the_input_image(make_driver):
    driver, _, _ = make_driver()
    image = Image.new("RGB", (16, 4), (255, 255, 255))

    driver.show(image)

    assert image.size == (16, 4)
    assert image.getpixel((0, 0)) == (255, 255, 255)


@pytest.mark.parametrize("bpp", [16, 32])
def test_clear_writes_zero_bytes(make_driver, bpp):
    driver, device, stride = make_driver(bpp = bpp)
    driver.show(Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255)))

    driver.clear()

    assert device.read_bytes() == b"\x00" * (stride * HEIGHT)


def test_clear_overwrites_junk(make_driver):
    driver, device, stride = make_driver()

    driver.clear()

    assert device.read_bytes() == b"\x00" * (stride * HEIGHT)


def test_close_can_be_called_twice(make_driver):
    driver, _, _ = make_driver()

    driver.close()
    driver.close()


KDSETMODE = 0x4B3A
KD_TEXT = 0
KD_GRAPHICS = 1


@pytest.fixture
def ioctls(monkeypatch):
    from core.hal.drivers import framebuffer

    calls = []
    monkeypatch.setattr(framebuffer.fcntl, "ioctl", lambda fd, request, arg = 0: calls.append((fd, request, arg)))
    return calls


def make_with_console(tmp_path, console, **kwargs):
    from core.hal.drivers.framebuffer import Framebuffer

    device, sysfs, stride = make_fb(tmp_path, **kwargs)
    driver = Framebuffer(device = str(device), sysfs = str(sysfs), console = console)
    return driver, device, stride


def test_no_console_issues_no_ioctl(make_driver, ioctls):
    driver, _, _ = make_driver()

    driver.close()

    assert ioctls == []


def test_console_none_opens_nothing(make_driver, monkeypatch):
    import builtins

    opened = []
    real = builtins.open
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: (opened.append(str(f)), real(f, *a, **k))[1])

    make_driver()

    assert not any("tty" in name for name in opened)


def test_console_is_switched_to_graphics_at_construction(tmp_path, ioctls):
    console = tmp_path / "tty1"
    console.write_bytes(b"")

    make_with_console(tmp_path, str(console))

    assert [(r, a) for _, r, a in ioctls] == [(KDSETMODE, KD_GRAPHICS)]


def test_close_switches_console_back_to_text_on_same_fd(tmp_path, ioctls):
    console = tmp_path / "tty1"
    console.write_bytes(b"")
    driver, _, _ = make_with_console(tmp_path, str(console))

    driver.close()

    assert [(r, a) for _, r, a in ioctls] == [(KDSETMODE, KD_GRAPHICS), (KDSETMODE, KD_TEXT)]
    assert ioctls[0][0] == ioctls[1][0]


def test_close_closes_the_console_fd(tmp_path, ioctls):
    import os

    console = tmp_path / "tty1"
    console.write_bytes(b"")
    driver, _, _ = make_with_console(tmp_path, str(console))
    fd = ioctls[0][0]

    driver.close()

    with pytest.raises(OSError):
        os.fstat(fd)


def test_second_close_does_nothing(tmp_path, ioctls):
    console = tmp_path / "tty1"
    console.write_bytes(b"")
    driver, _, _ = make_with_console(tmp_path, str(console))
    driver.close()
    count = len(ioctls)

    driver.close()

    assert len(ioctls) == count


def test_show_and_clear_work_with_console(tmp_path, ioctls):
    console = tmp_path / "tty1"
    console.write_bytes(b"")
    driver, device, stride = make_with_console(tmp_path, str(console))

    driver.show(Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255)))
    assert JUNK not in device.read_bytes()
    driver.clear()

    assert device.read_bytes() == b"\x00" * (stride * HEIGHT)


def test_missing_console_does_not_raise_and_warns(tmp_path, ioctls, caplog):
    with caplog.at_level(logging.WARNING):
        driver, device, stride = make_with_console(tmp_path, str(tmp_path / "nodir" / "tty1"))

    assert any(r.levelno == logging.WARNING for r in caplog.records)
    driver.show(Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255)))
    driver.clear()
    assert device.read_bytes() == b"\x00" * (stride * HEIGHT)
    driver.close()
    assert ioctls == []


def test_unopenable_console_permission_error(tmp_path, ioctls, caplog, monkeypatch):
    import builtins
    import os

    console = tmp_path / "tty1"
    console.write_bytes(b"")

    def deny(path, *args, **kwargs):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(os, "open", deny)
    monkeypatch.setattr(builtins, "open", _deny_console(builtins.open, str(console)))

    with caplog.at_level(logging.WARNING):
        driver, _, _ = make_with_console(tmp_path, str(console))

    assert any(r.levelno == logging.WARNING for r in caplog.records)
    driver.close()
    assert ioctls == []


def _deny_console(real, console):
    def wrapper(path, *args, **kwargs):
        if str(path) == console:
            raise PermissionError(13, "denied")
        return real(path, *args, **kwargs)

    return wrapper


def test_ioctl_failure_does_not_raise_and_warns(tmp_path, monkeypatch, caplog):
    from core.hal.drivers import framebuffer

    def fail(*args, **kwargs):
        raise OSError(25, "not a tty")

    monkeypatch.setattr(framebuffer.fcntl, "ioctl", fail)
    console = tmp_path / "tty1"
    console.write_bytes(b"")

    with caplog.at_level(logging.WARNING):
        driver, device, stride = make_with_console(tmp_path, str(console))

    assert any(r.levelno == logging.WARNING for r in caplog.records)
    driver.clear()
    assert device.read_bytes() == b"\x00" * (stride * HEIGHT)
    driver.close()
