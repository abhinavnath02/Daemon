"""Draws the launcher icon (the clipped-corner D mark) into assets/icon.ico. Needs Pillow."""
import pathlib
from PIL import Image, ImageDraw

OUT = pathlib.Path(__file__).resolve().parent.parent / 'assets' / 'icon.ico'
YELLOW, BG = (245, 231, 27, 255), (7, 8, 12, 255)


def draw(size=256):
    s = size / 64
    im = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    frame = [(4, 4), (44, 4), (60, 20), (60, 60), (20, 60), (4, 44)]
    d.polygon([(x * s, y * s) for x, y in frame], fill=BG, outline=YELLOW, width=max(2, int(3.2 * s)))
    outer = [(20, 18), (35, 18), (44, 27), (44, 37), (35, 46), (20, 46)]
    inner = [(26, 24), (33, 24), (38, 29), (38, 35), (33, 40), (26, 40)]
    d.polygon([(x * s, y * s) for x, y in outer], fill=YELLOW)
    d.polygon([(x * s, y * s) for x, y in inner], fill=BG)
    return im


if __name__ == '__main__':
    OUT.parent.mkdir(exist_ok=True)
    draw().save(OUT, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print('wrote', OUT)
