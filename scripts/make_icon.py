"""The app icon (app/web/static/img/invest2.ico): the console's brand mark, "i2" on a verified-green rounded square.
Used by the desktop shortcut and as the browser favicon. Run again only if the mark changes."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "app" / "web" / "static" / "img" / "invest2.ico"
GREEN, INK = (99, 209, 142, 255), (12, 26, 16, 255)
SIZE = 512


def font(px: int) -> ImageFont.FreeTypeFont:
    for name in ("consolab.ttf", "segoeuib.ttf", "arialbd.ttf"):
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            continue
    return ImageFont.load_default()


img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
draw = ImageDraw.Draw(img)
draw.rounded_rectangle((16, 16, SIZE - 16, SIZE - 16), radius=112, fill=GREEN)
f = font(300)
box = draw.textbbox((0, 0), "i2", font=f)
w, h = box[2] - box[0], box[3] - box[1]
draw.text(((SIZE - w) / 2 - box[0], (SIZE - h) / 2 - box[1] - 6), "i2", font=f, fill=INK)
OUT.parent.mkdir(parents=True, exist_ok=True)
img.save(OUT, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.resize((256, 256), Image.LANCZOS).save(OUT.with_suffix(".png"))
print(OUT)
