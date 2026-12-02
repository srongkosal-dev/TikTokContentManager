"""Draw the application icon (assets/app.ico, assets/app.png) with Pillow.

Run once before building:  .venv\\Scripts\\python.exe packaging\\make_icon.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SIZE = 1024


def draw() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    # Vertical purple gradient in a rounded square.
    grad = Image.new("RGBA", (SIZE, SIZE))
    top, bottom = (167, 139, 250), (109, 40, 217)
    gd = ImageDraw.Draw(grad)
    for y in range(SIZE):
        k = y / (SIZE - 1)
        gd.line([(0, y), (SIZE, y)], fill=tuple(int(a + (b - a) * k) for a, b in zip(top, bottom)) + (255,))
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle([40, 40, SIZE - 40, SIZE - 40], radius=220, fill=255)
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    # Vertical "phone/video" frame.
    d.rounded_rectangle([300, 190, 724, 834], radius=70, outline=(255, 255, 255, 255), width=46)
    # Play triangle.
    d.polygon([(450, 380), (450, 644), (640, 512)], fill=(255, 255, 255, 255))
    return img


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    img = draw()
    img.resize((256, 256), Image.LANCZOS).save(ASSETS / "app.png")
    img.save(ASSETS / "app.ico", sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (40, 40),
                                        (48, 48), (64, 64), (128, 128), (256, 256)])
    print("Wrote", ASSETS / "app.ico")


if __name__ == "__main__":
    main()
