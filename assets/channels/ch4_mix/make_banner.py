"""ch4_mix '속사정상점' YouTube banner (2560x1440). Same palette as make_profile.py.
Reference pattern (T-069, 원정상·득템·냠냠·푸짐스·발명킹밥테일 channel pages): one brand color + one bold line,
everything inside the 1235x338 safe area that shows on every device.
Run: python assets/channels/ch4_mix/make_banner.py  -> assets/channels/ch4_mix/banner.png"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
W, H = 2560, 1440
SAFE_W, SAFE_H = 1235, 338
INNER, OUTER = (240, 104, 78), (138, 26, 52)  # make_profile.py palette
CREAM, YELLOW = (255, 244, 224), (255, 212, 0)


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
    # icon: the profile picture (keyhole box), left of the text, inside the safe area
    icon = Image.open(HERE / "profile.png").convert("RGBA").resize((210, 210), Image.LANCZOS)
    parts = [("물건마다 숨은 ", CREAM), ("속사정", YELLOW)]
    tw = sum(d.textlength(t, font=f_big) for t, _ in parts)
    gap = 36
    total = 210 + gap + tw
    x0 = (W - total) / 2
    cy = H / 2
    img.paste(icon, (int(x0), int(cy - 105)), icon)
    x = x0 + 210 + gap
    for t, col in parts:
        d.text((x, cy - 30), t, font=f_big, fill=col, anchor="lm", stroke_width=4, stroke_fill=OUTER)
        x += d.textlength(t, font=f_big)
    d.text((x0 + 210 + gap, cy + 62), "왜 만들었고, 왜 쓰고, 왜 품절됐는지", font=f_small, fill=CREAM, anchor="lm")
    assert total <= SAFE_W, total
    img.save(HERE / "banner.png", optimize=True)
    print("saved", HERE / "banner.png", int(total))


if __name__ == "__main__":
    main()
