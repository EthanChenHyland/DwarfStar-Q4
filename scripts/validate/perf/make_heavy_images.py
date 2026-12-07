"""M6 image-heavy inputs (synthetic, deterministic), drawn with the packaged Splash runtime's Pillow:

    <runtime>/python/bin/python3 -I -B scripts/validate/perf/make_heavy_images.py OUT_DIR

errors.png   640 x 320     a small status card: "Errors today: 17"
large.png    2560 x 1600   a busy CI dashboard (4,096,000 px, just under Splash's 4,194,304-pixel cap): many panels of
                            small text; one panel says build #8841 failed in test_payment_refund, another queue depth 342
"""
import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path("/System/Library/Fonts")


def errors():
    image = Image.new("RGB", (640, 320), (246, 247, 249))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((30, 30, 610, 290), radius=18, fill="white", outline=(210, 214, 220), width=2)
    draw.text((60, 60), "Service health", fill=(90, 96, 105), font=ImageFont.truetype(str(FONTS / "SFNS.ttf"), 26))
    draw.text((60, 130), "Errors today: 17", fill=(200, 40, 40), font=ImageFont.truetype(str(FONTS / "Helvetica.ttc"), 54))
    return image


def large():
    rng = random.Random(8841)
    image = Image.new("RGB", (2560, 1600), (24, 26, 31))
    draw = ImageDraw.Draw(image)
    small = ImageFont.truetype(str(FONTS / "Menlo.ttc"), 18)
    title = ImageFont.truetype(str(FONTS / "SFNS.ttf"), 26)
    services = ["auth", "billing", "search", "ledger", "mailer", "images", "export", "gateway", "notify", "audit", "quotas", "sync"]
    for column in range(4):
        for row in range(3):
            x, y = 40 + column * 630, 40 + row * 520
            draw.rounded_rectangle((x, y, x + 600, y + 490), radius=14, fill=(36, 39, 46))
            panel = column * 3 + row
            if panel == 5:
                draw.text((x + 24, y + 20), "Builds", fill=(230, 230, 235), font=title)
                lines = [f"#88{30 + i} {'passed' if i != 11 else 'FAILED'}" for i in range(12)]
                for i, line in enumerate(lines):
                    color = (235, 80, 80) if "FAILED" in line else (140, 200, 150)
                    draw.text((x + 24, y + 70 + i * 30), line + ("  in test_payment_refund" if "FAILED" in line else ""), fill=color, font=small)
            elif panel == 9:
                draw.text((x + 24, y + 20), "Queues", fill=(230, 230, 235), font=title)
                for i, name in enumerate(["ingest", "render", "email", "webhooks"]):
                    depth = 342 if name == "render" else rng.randint(0, 40)
                    draw.text((x + 24, y + 80 + i * 40), f"{name:<10} depth {depth}", fill=(200, 205, 215), font=small)
            else:
                draw.text((x + 24, y + 20), f"{services[panel].title()} latency", fill=(230, 230, 235), font=title)
                points = [(x + 30 + i * 18, y + 380 - rng.randint(20, 280)) for i in range(31)]
                draw.line(points, fill=(110, 150, 230), width=3)
                draw.text((x + 24, y + 420), f"p50 {rng.randint(8, 90)} ms   p95 {rng.randint(100, 400)} ms", fill=(170, 175, 185), font=small)
    return image


def main(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for name, draw in (("errors.png", errors), ("large.png", large)):
        image = draw()
        image.save(out / name, format="PNG", optimize=True)
        manifest[name] = {"width": image.width, "height": image.height, "pixels": image.width * image.height, "bytes": (out / name).stat().st_size}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps(manifest))


if __name__ == "__main__":
    main(sys.argv[1])
