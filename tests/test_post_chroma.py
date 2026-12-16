import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, JpegImagePlugin

import cv2

from post import chroma
from post.chroma import main, reduce_chroma

ROOT = Path(__file__).resolve().parent.parent
W, H = 256, 192


def ycc(image):
    return np.asarray(image.convert("YCbCr")).astype(np.float64)


def from_ycc(y, cb, cr):
    planes = [np.clip(np.rint(p), 0, 255).astype(np.uint8) for p in (y, cb, cr)]
    return Image.merge("YCbCr", [Image.fromarray(p) for p in planes]).convert("RGB")


def rgb(array):
    return Image.fromarray(np.clip(np.rint(array), 0, 255).astype(np.uint8), "RGB")


def blur_baseline(channel):
    small = Image.fromarray(channel.astype(np.uint8)).reduce(4)
    return np.asarray(small.resize(channel.shape[::-1], Image.BILINEAR)).astype(np.float64)


def edge_images():
    rng = np.random.default_rng(3)
    clean = np.zeros((H, W, 3))
    clean[:, : W // 2] = (90, 20, 20)
    clean[:, W // 2 :] = (200, 200, 200)
    noisy = clean + rng.normal(0, 8, clean.shape)
    return rgb(clean), rgb(noisy)


def test_same_size_and_mode():
    rng = np.random.default_rng(1)
    image = rgb(rng.integers(60, 190, (H, W, 3)))
    out = reduce_chroma(image)
    assert out.size == image.size
    assert out.mode == "RGB"
    assert out is not image


def test_input_not_modified():
    rng = np.random.default_rng(1)
    image = rgb(rng.integers(60, 190, (H, W, 3)))
    before = np.asarray(image).copy()
    reduce_chroma(image)
    assert np.array_equal(np.asarray(image), before)


def test_luma_unchanged():
    rng = np.random.default_rng(2)
    base = np.linspace(70, 180, W)[None, :, None] + rng.normal(0, 10, (H, W, 3))
    image = rgb(base)
    out = reduce_chroma(image)
    diff = np.abs(ycc(out)[..., 0] - ycc(image)[..., 0])
    assert diff.max() <= 1


def test_flat_grey_chroma_noise_reduced():
    rng = np.random.default_rng(4)
    y = np.full((H, W), 128.0)
    cb = 128 + rng.normal(0, 10, (H, W))
    cr = 128 + rng.normal(0, 10, (H, W))
    image = from_ycc(y, cb, cr)
    out = reduce_chroma(image)
    before = ycc(image)
    after = ycc(out)
    for c in (1, 2):
        assert after[..., c].std() * 3 <= before[..., c].std()


def test_uniform_colour_unchanged():
    image = Image.new("RGB", (W, H), (180, 90, 60))
    out = np.asarray(reduce_chroma(image)).astype(int)
    assert np.abs(out - np.array([180, 90, 60])).max() <= 2


def test_edge_bleed_limited():
    clean, noisy = edge_images()
    out = ycc(reduce_chroma(noisy))
    ref = ycc(clean)
    mid = W // 2
    for lo, hi in ((0, mid - 6), (mid + 6, W)):
        for c in (1, 2):
            err = np.abs(out[:, lo:hi, c] - ref[:, lo:hi, c]).mean()
            assert err < 2.5


def test_edge_better_than_box_blur():
    clean, noisy = edge_images()
    out = ycc(reduce_chroma(noisy))
    ref = ycc(clean)
    noisy_ycc = ycc(noisy)
    mid = W // 2
    band = slice(mid - 4, mid + 4)
    for c in (1, 2):
        guided = np.abs(out[:, band, c] - ref[:, band, c]).mean()
        blur = np.abs(blur_baseline(noisy_ycc[..., c])[:, band] - ref[:, band, c]).mean()
        assert guided < blur


def test_thin_red_line_keeps_chroma():
    array = np.full((H, W, 3), 128.0)
    array[:, 100:102] = (255, 0, 0)
    image = rgb(array)
    out = ycc(reduce_chroma(image))
    grey_cr = ycc(Image.new("RGB", (1, 1), (128, 128, 128)))[0, 0, 2]
    centre = out[H // 2, 100:102, 2].mean()
    assert centre > grey_cr + 25


def test_parameters_change_output():
    _, noisy = edge_images()
    base = np.asarray(reduce_chroma(noisy)).astype(int)
    other_radius = np.asarray(reduce_chroma(noisy, radius=4)).astype(int)
    other_eps = np.asarray(reduce_chroma(noisy, eps=2000.0)).astype(int)
    assert not np.array_equal(base, other_radius)
    assert not np.array_equal(base, other_eps)


def test_scale_two_works():
    _, noisy = edge_images()
    out = reduce_chroma(noisy, scale=2)
    assert out.size == noisy.size
    assert not np.array_equal(np.asarray(out), np.asarray(reduce_chroma(noisy)))


@pytest.mark.parametrize("scale", [2, 4])
def test_size_not_divisible_by_scale(scale):
    rng = np.random.default_rng(5)
    image = rgb(rng.integers(60, 190, (187, 250, 3)))
    out = reduce_chroma(image, scale=scale)
    assert out.size == (250, 187)
    assert out.mode == "RGB"


@pytest.fixture
def source(tmp_path):
    rng = np.random.default_rng(6)
    image = rgb(rng.integers(60, 190, (96, 128, 3)))
    exif = Image.Exif()
    exif[0x010F] = "TestMake"
    path = tmp_path / "in.jpg"
    image.save(path, quality=90, subsampling=2, exif=exif)
    return path


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "post.chroma", *map(str, args)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_cli_writes_jpeg_444_with_exif(source, tmp_path):
    out = tmp_path / "out.jpg"
    result = run_cli(source, out)
    assert result.returncode == 0
    with Image.open(out) as img:
        assert img.format == "JPEG"
        assert img.size == (128, 96)
        assert JpegImagePlugin.get_sampling(img) == 0
        assert img.getexif()[0x010F] == "TestMake"
        out_exif = img.info["exif"]
    with Image.open(source) as img:
        assert out_exif == img.info["exif"]


def test_cli_default_quality_is_95(source, tmp_path):
    out = tmp_path / "out.jpg"
    run_cli(source, out)
    ref = tmp_path / "ref.jpg"
    Image.new("RGB", (16, 16)).save(ref, quality=95)
    with Image.open(out) as a, Image.open(ref) as b:
        assert a.quantization == b.quantization


def test_cli_quality_option(source, tmp_path):
    out = tmp_path / "out.jpg"
    ref = tmp_path / "ref.jpg"
    assert run_cli(source, out, "--quality", 60).returncode == 0
    Image.new("RGB", (16, 16)).save(ref, quality=60)
    with Image.open(out) as a, Image.open(ref) as b:
        assert a.quantization == b.quantization


def test_cli_filter_options(source, tmp_path):
    a = tmp_path / "a.jpg"
    b = tmp_path / "b.jpg"
    assert run_cli(source, a).returncode == 0
    result = run_cli(source, b, "--scale", 2, "--radius", 3, "--eps", 10)
    assert result.returncode == 0
    assert a.read_bytes() != b.read_bytes()


def test_cli_missing_input(tmp_path):
    out = tmp_path / "out.jpg"
    result = run_cli(tmp_path / "nope.jpg", out)
    assert result.returncode != 0
    assert not out.exists()


def test_main_returns_zero(source, tmp_path):
    out = tmp_path / "out.jpg"
    assert main([str(source), str(out)]) == 0
    assert out.exists()


def test_main_missing_input(tmp_path):
    out = tmp_path / "out.jpg"
    code = main([str(tmp_path / "nope.jpg"), str(out)])
    assert code != 0
    assert not out.exists()


def test_opencv_uses_one_thread():
    assert cv2.getNumThreads() == 1


def test_filter_file_writes_jpeg_444_with_exif(source, tmp_path):
    out = tmp_path / "out.jpg"
    chroma.filter_file(source, out)
    with Image.open(out) as img:
        assert img.format == "JPEG"
        assert img.size == (128, 96)
        assert JpegImagePlugin.get_sampling(img) == 0
        assert img.getexif()[0x010F] == "TestMake"


def test_filter_file_matches_reduce_chroma(source, tmp_path):
    out = tmp_path / "out.jpg"
    chroma.filter_file(source, out, scale=2, radius=3, eps=10.0, quality=100)
    with Image.open(source) as img:
        expected = reduce_chroma(img.convert("RGB"), 2, 3, 10.0)
    with Image.open(out) as img:
        diff = np.abs(np.asarray(img.convert("RGB")).astype(int) - np.asarray(expected).astype(int))
    assert diff.mean() < 3


def test_filter_file_quality(source, tmp_path):
    out = tmp_path / "out.jpg"
    ref = tmp_path / "ref.jpg"
    chroma.filter_file(source, out, quality=60)
    Image.new("RGB", (16, 16)).save(ref, quality=60)
    with Image.open(out) as a, Image.open(ref) as b:
        assert a.quantization == b.quantization


def test_filter_file_in_place(source):
    before = source.read_bytes()
    chroma.filter_file(source, source)
    assert source.read_bytes() != before
    with Image.open(source) as img:
        assert img.size == (128, 96)
        assert JpegImagePlugin.get_sampling(img) == 0
        assert img.getexif()[0x010F] == "TestMake"


def test_filter_file_missing_input_raises(tmp_path):
    out = tmp_path / "out.jpg"
    with pytest.raises(OSError):
        chroma.filter_file(tmp_path / "nope.jpg", out)
    assert not out.exists()


def test_filter_file_invalid_input_raises_and_keeps_output(tmp_path):
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not a jpeg")
    out = tmp_path / "out.jpg"
    with pytest.raises(OSError):
        chroma.filter_file(bad, out)
    assert not out.exists()


def test_main_uses_filter_file(source, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("post.chroma.filter_file", lambda *a, **k: calls.append((a, k)))
    out = tmp_path / "out.jpg"
    assert main([str(source), str(out), "--scale", "2", "--radius", "3", "--eps", "10", "--quality", "70"]) == 0
    assert len(calls) == 1
    args, kwargs = calls[0]
    flat = list(args) + list(kwargs.values())
    assert 2 in flat and 3 in flat and 10.0 in flat and 70 in flat


def test_main_returns_nonzero_when_filter_file_raises(source, tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("x")

    monkeypatch.setattr("post.chroma.filter_file", boom)
    assert main([str(source), str(tmp_path / "out.jpg")]) != 0


@pytest.mark.parametrize("mode", [0o644, 0o640])
def test_filter_file_in_place_keeps_file_mode(source, mode):
    source.chmod(mode)
    chroma.filter_file(source, source)
    assert source.stat().st_mode & 0o777 == mode


def srgb_profile():
    from PIL import ImageCms

    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def test_filter_file_keeps_icc_profile(tmp_path):
    profile = srgb_profile()
    src = tmp_path / "icc.jpg"
    Image.new("RGB", (64, 48), (120, 80, 60)).save(src, quality=90, icc_profile=profile)
    out = tmp_path / "out.jpg"
    chroma.filter_file(src, out)
    with Image.open(out) as img:
        assert img.info.get("icc_profile") == profile


def test_filter_file_in_place_keeps_icc_profile(tmp_path):
    profile = srgb_profile()
    src = tmp_path / "icc.jpg"
    Image.new("RGB", (64, 48), (120, 80, 60)).save(src, quality=90, icc_profile=profile)
    chroma.filter_file(src, src)
    with Image.open(src) as img:
        assert img.info.get("icc_profile") == profile


def test_filter_file_without_icc_writes_none(source, tmp_path):
    out = tmp_path / "out.jpg"
    chroma.filter_file(source, out)
    with Image.open(out) as img:
        assert "icc_profile" not in img.info
