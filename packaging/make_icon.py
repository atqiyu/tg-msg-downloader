"""生成应用图标（PNG / ICO）。仅打包维护时使用，需要 Pillow。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
SIZE = 1024


def lerp(a: int, b: int, t: float) -> int:
    return int(round(a + (b - a) * t))


def make_icon() -> Image.Image:
    # 左上 #4f8cff → 右下 #22d3ee 的斜向渐变
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    pixels = image.load()
    start = (79, 140, 255)
    end = (34, 211, 238)
    for y in range(SIZE):
        for x in range(SIZE):
            t = (x + y) / (2 * (SIZE - 1))
            pixels[x, y] = (
                lerp(start[0], end[0], t),
                lerp(start[1], end[1], t),
                lerp(start[2], end[2], t),
                255,
            )

    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, SIZE - 1, SIZE - 1), radius=272, fill=255
    )
    image.putalpha(mask)

    draw = ImageDraw.Draw(image)

    def p(x: float, y: float) -> tuple[float, float]:
        return (x / 64 * SIZE, y / 64 * SIZE)

    white = (255, 255, 255, 246)
    light = (191, 219, 254, 255)
    blue = (59, 110, 246, 150)

    # 纸飞机主体
    draw.polygon(
        [
            p(49.5, 15.5),
            p(12.8, 29.7),
            p(22.1, 32.9),
            p(25.4, 43.3),
            p(30.8, 36.9),
            p(39.7, 43.5),
            p(46.3, 14.9),
        ],
        fill=white,
    )
    # 机翼折面
    draw.polygon([p(22.1, 32.9), p(43.5, 18.7), p(28.4, 35.0), p(27.8, 41.2)], fill=light)
    # 折痕阴影
    draw.polygon([p(28.4, 35.0), p(43.5, 18.7), p(31.0, 36.2), p(30.5, 41.8)], fill=blue)
    return image


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon = make_icon()
    icon.resize((512, 512), Image.LANCZOS).save(ASSETS / "icon.png")
    icon.resize((256, 256), Image.LANCZOS).save(ASSETS / "icon-256.png")
    icon.save(
        ASSETS / "icon.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("icons written to", ASSETS)


if __name__ == "__main__":
    main()
