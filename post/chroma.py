import argparse
import sys

import numpy as np
from PIL import Image


def box_mean(x, radius):
    k = 2 * radius + 1
    padded = np.pad(x, radius, mode = "edge")
    table = np.cumsum(np.cumsum(padded, 0, dtype = np.float64), 1)
    table = np.pad(table, ((1, 0), (1, 0)))
    total = table[k:, k:] - table[:-k, k:] - table[k:, :-k] + table[:-k, :-k]
    return (total / (k * k)).astype(np.float32)


def upscale(plane, size):
    resized = Image.fromarray(plane, mode = "F").resize(size, Image.BILINEAR)
    return np.array(resized, dtype = np.float32)


def reduce_chroma(image, scale = 4, radius = 2, eps = 50.0):
    y_img, cb_img, cr_img = image.convert("YCbCr").split()
    y = np.asarray(y_img, dtype = np.float32)
    guide = np.asarray(y_img.reduce(scale), dtype = np.float32)
    mean_g = box_mean(guide, radius)
    var_g = box_mean(guide * guide, radius) - mean_g * mean_g
    denom = var_g + np.float32(eps)

    planes = []
    for channel in (cb_img, cr_img):
        small = np.asarray(channel.reduce(scale), dtype = np.float32)
        mean_p = box_mean(small, radius)
        cov = box_mean(guide * small, radius) - mean_g * mean_p
        a = cov / denom
        b = mean_p - a * mean_g
        out = upscale(box_mean(a, radius), image.size)
        out *= y
        out += upscale(box_mean(b, radius), image.size)
        np.clip(out, 0, 255, out = out)
        planes.append(Image.fromarray(out.astype(np.uint8), "L"))
    return Image.merge("YCbCr", (y_img, *planes)).convert("RGB")


def main(argv = None):
    parser = argparse.ArgumentParser(description = "Guided chroma noise reduction")
    parser.add_argument("input")
    parser.add_argument("output")
    parser.add_argument("--scale", type = int, default = 4)
    parser.add_argument("--radius", type = int, default = 2)
    parser.add_argument("--eps", type = float, default = 50.0)
    parser.add_argument("--quality", type = int, default = 95)
    args = parser.parse_args(argv)
    try:
        with Image.open(args.input) as source:
            exif = source.info.get("exif")
            result = reduce_chroma(source.convert("RGB"), args.scale, args.radius, args.eps)
        options = {"quality": args.quality, "subsampling": 0}
        if exif:
            options["exif"] = exif
        result.save(args.output, "JPEG", **options)
    except Exception as error:
        print(f"chroma: {error}", file = sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
