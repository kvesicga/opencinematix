import argparse
import sys

import cv2
import numpy as np
from PIL import Image

cv2.setNumThreads(2)


def reduce_chroma(image, scale = 4, radius = 2, eps = 50.0):
    ycc = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2YCrCb)
    height, width = ycc.shape[:2]
    size = (max(1, width // scale), max(1, height // scale))
    small = cv2.resize(ycc, size, interpolation = cv2.INTER_AREA).astype(np.float32)
    kernel = (2 * radius + 1, 2 * radius + 1)

    def mean(x):
        return cv2.boxFilter(x, -1, kernel, borderType = cv2.BORDER_REPLICATE)

    def upscale(x):
        return cv2.resize(x, (width, height), interpolation = cv2.INTER_LINEAR)

    guide = small[..., 0]
    mean_g = mean(guide)
    denom = mean(guide * guide) - mean_g * mean_g + np.float32(eps)
    y = ycc[..., 0].astype(np.float32)
    out = ycc.copy()
    for channel in (1, 2):
        plane = small[..., channel]
        mean_p = mean(plane)
        a = (mean(guide * plane) - mean_g * mean_p) / denom
        b = mean_p - a * mean_g
        chroma = cv2.multiply(upscale(mean(a)), y) + upscale(mean(b))
        out[..., channel] = np.clip(chroma, 0, 255).astype(np.uint8)
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_YCrCb2RGB), "RGB")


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
