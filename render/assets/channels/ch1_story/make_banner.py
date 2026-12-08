"""ch1_story '발견상점' YouTube banner (2560x1440, T-072a). Same palette as make_profile.py (teal -> navy).
Pattern = ch4_mix/make_banner.py (T-069 reference channel pages): one brand color + one bold line + profile icon,
everything inside the 1546x423 safe area (YouTube: visible on every device).
Run: python assets/channels/ch1_story/make_banner.py  -> assets/channels/ch1_story/banner.png"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
W, H = 2560, 1440
SAFE_W, SAFE_H = 1546, 423
INNER, OUTER = (34, 120, 128), (16, 38, 66)  # make_profile.py palette
TEXT, ACCENT, STROKE = (255, 250, 236), (255, 212, 0), (12, 30, 52)
LINE = [("알고 보면 ", TEXT), ("신기한", ACCENT), (" 물건 이야기", TEXT)]
SUB = "발명 비하인드 · 반전 역사 · 탄생 배경"
ICON = HERE / "profile.png"
STROKE_W = 4  # outline only on parts whose color differs from STROKE
OUT = HERE / "banner.png"


def radial_bg():
    small = Image.new("RGB", (256, 144))
    px = small.load()
    for y in range(144):
        for x in range(256):
            d = min(1.0, (((x - 128) / 128) ** 2 + ((y - 72) / 72) ** 2) ** 0.5)
            px[x, y] = tuple(int(INNER[i] * (1 - d) + OUTER[i] * d) for i in range(3))
    return small.resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(8))


def main():
    img = radial_bg()
    d = ImageDraw.Draw(img)
    bold = ROOT / "assets/fonts/Pretendard-Bold.otf"
    f_big = ImageFont.truetype(str(bold), 112)
    f_small = ImageFont.truetype(str(bold), 50)
    isz, gap = 220, 40
    icon = Image.open(ICON).convert("RGBA").resize((isz, isz), Image.LANCZOS)
    tw = max(sum(d.textlength(t, font=f_big) for t, _ in LINE), d.textlength(SUB, font=f_small))
    total = isz + gap + tw
    assert total <= SAFE_W and isz <= SAFE_H, (total, isz)
    x0 = (W - total) / 2
    cy = H / 2
    img.paste(icon, (int(x0), int(cy - isz / 2)), icon)
    x = x0 + isz + gap
    for t, col in LINE:
        d.text((x, cy - 30), t, font=f_big, fill=col, anchor="lm", stroke_width=0 if col == STROKE else STROKE_W, stroke_fill=STROKE)
        x += d.textlength(t, font=f_big)
    d.text((x0 + isz + gap, cy + 66), SUB, font=f_small, fill=TEXT, anchor="lm")
    tmp = OUT.with_name(OUT.stem + ".tmp.png")
    img.save(tmp, optimize=True)
    tmp.replace(OUT)
    print("saved", OUT, int(total))


if __name__ == "__main__":
    main()
