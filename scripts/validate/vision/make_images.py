"""Draw M4's three synthetic vision test images, deterministically (no personal content, no OCR involved).

    <runtime>/python/bin/python3 -I -B scripts/validate/vision/make_images.py OUT_DIR

Run with the packaged Splash runtime's Python, which has Pillow; nothing is installed. Fonts are macOS system fonts.

A  text.png      large text "Q4 VISION TEST 731"
B  shapes.png    a red circle on the left, a green triangle at the top right, a blue square below the triangle
C  code.png      an editor-like code snippet: TIMEOUT_MS = 4500, and a loop that assigns instead of accumulating
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path("/System/Library/Fonts")
EXPECTED = {
    "text.png": {"text": "Q4 VISION TEST 731"},
    "shapes.png": {"left": "red circle", "above_square": "green triangle", "count": 3},
    "code.png": {"TIMEOUT_MS": 4500, "bug": "result = p assigns instead of adding (should be result += p)"},
}


def text_image():
    image = Image.new("RGB", (640, 160), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(FONTS / "Helvetica.ttc"), 52)
    text = EXPECTED["text.png"]["text"]
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    draw.text(((640 - (right - left)) / 2 - left, (160 - (bottom - top)) / 2 - top), text, fill="black", font=font)
    return image


def shapes_image():
    image = Image.new("RGB", (480, 320), "white")
    draw = ImageDraw.Draw(image)
    draw.ellipse((40, 110, 140, 210), fill=(220, 30, 30))          # red circle, left, middle
    draw.polygon([(330, 30), (280, 120), (380, 120)], fill=(30, 160, 60))  # green triangle, top right
    draw.rectangle((280, 190, 380, 290), fill=(30, 70, 220))         # blue square, bottom right, below the triangle
    return image


def code_image():
    lines = ["TIMEOUT_MS = 4500", "", "def total(prices):", "    result = 0", "    for p in prices:", "        result = p",
             "    return result"]
    image = Image.new("RGB", (640, 288), (30, 32, 38))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 640, 28), fill=(48, 50, 58))
    title = ImageFont.truetype(str(FONTS / "SFNS.ttf"), 15)
    draw.text((12, 6), "billing.py", fill=(200, 200, 200), font=title)
    mono = ImageFont.truetype(str(FONTS / "Menlo.ttc"), 22)
    for index, line in enumerate(lines):
        y = 44 + index * 33
        draw.text((14, y), f"{index + 1:>2}", fill=(110, 110, 120), font=mono)
        draw.text((64, y), line, fill=(230, 230, 230), font=mono)
    return image


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for name, draw in (("text.png", text_image), ("shapes.png", shapes_image), ("code.png", code_image)):
        image = draw()
        image.save(out / name, format="PNG", optimize=True)
        manifest[name] = {"width": image.width, "height": image.height, "bytes": (out / name).stat().st_size, "expected": EXPECTED[name]}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
