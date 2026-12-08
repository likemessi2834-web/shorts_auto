"""ch4 '속사정상점' 채널 프로필 이미지 (T-068). 코드로 직접 그린 원본 디자인(ch1 make_profile.py와 같은 방식).
컨셉: '물건의 숨은 사정' - 뚜껑이 살짝 열린 상자에서 새어 나오는 빛 + 상자 앞면의 열쇠 구멍(속을 들여다봄).
색: 산호~진홍 바탕(ch1 청록·연두 띠, ch2 연보라, ch3 회색과 겹치지 않음) + 크라프트 상자 + 노란 빛.
출력:
  assets/channels/ch4_mix/profile.png              1024x1024, 원 밖 투명 (영상 속 ① 배지 옆 아바타, ch1과 같은 규격)
  assets/channels/ch4_mix/channel_profile_800.png  800x800, 정사각 꽉 찬 바탕 (유튜브 채널 프로필 업로드용, 원형으로 잘려도 핵심이 원 안)
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[3]  # assets/channels/ch4_mix/ -> project root
OUT_DIR = ROOT / "assets" / "channels" / "ch4_mix"
S = 2048  # supersample


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


def rot(pts, cx, cy, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in pts]


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def draw_art():
    # 1) background: radial gradient coral -> deep crimson (fills the whole square)
    bg = Image.new("RGB", (S, S))
    px = bg.load()
    inner, outer = (240, 104, 78), (138, 26, 52)
    cx0, cy0 = S * 0.5, S * 0.40
    maxd = S * 0.78
    for y in range(S):
        for x in range(S):
            t = min(1.0, math.hypot(x - cx0, y - cy0) / maxd)
            px[x, y] = lerp(inner, outer, t ** 1.1)

    # box geometry (all inside the inscribed circle: farthest corner ~0.40*S from center)
    bx0, bx1 = S * 0.24, S * 0.76
    by0, by1 = S * 0.47, S * 0.79
    lid_h = S * 0.105
    over = S * 0.03  # lid overhang

    # 2) light leaking out of the opened lid (glow + rays), drawn under the box
    glow = Image.new("L", (S, S), 0)
    gd = ImageDraw.Draw(glow)
    gd.ellipse([S * 0.26, S * 0.22, S * 0.74, S * 0.56], fill=200)
    glow = glow.filter(ImageFilter.GaussianBlur(S * 0.05))
    bg.paste((255, 214, 90), (0, 0), glow)
    d = ImageDraw.Draw(bg, "RGBA")
    ox, oy = S * 0.5, by0
    for ang, w in [(-38, 0.05), (-12, 0.06), (14, 0.06), (40, 0.05)]:
        a = math.radians(ang - 90)
        L = S * 0.30
        perp = a + math.pi / 2
        tip = (ox + L * math.cos(a), oy + L * math.sin(a))
        hw = S * w / 2
        p = [(ox + S * 0.03 * math.cos(perp), oy + S * 0.03 * math.sin(perp)),
             (ox - S * 0.03 * math.cos(perp), oy - S * 0.03 * math.sin(perp)),
             (tip[0] - hw * math.cos(perp), tip[1] - hw * math.sin(perp)),
             (tip[0] + hw * math.cos(perp), tip[1] + hw * math.sin(perp))]
        d.polygon(p, fill=(255, 226, 110, 170))
    # bright opening slit just above the box top
    d.polygon([(bx0 + S * 0.02, by0 + 2), (bx1 - S * 0.02, by0 + 2), (bx1 - S * 0.05, by0 - S * 0.055),
               (bx0 + S * 0.06, by0 - S * 0.10)], fill=(255, 236, 150, 255))

    # 3) soft shadow under box + lid
    sh = Image.new("L", (S, S), 0)
    sd = ImageDraw.Draw(sh)
    off = S * 0.02
    sd.rectangle([bx0 + off, by0 + off, bx1 + off, by1 + off], fill=120)
    sh = sh.filter(ImageFilter.GaussianBlur(S * 0.014))
    bg.paste((60, 8, 22), (0, 0), sh)
    d = ImageDraw.Draw(bg, "RGBA")

    # 4) box front (kraft) with a darker bottom band for depth
    kraft, kraft_dk, kraft_lt = (246, 210, 150), (214, 166, 104), (255, 232, 190)
    d.rectangle([bx0, by0, bx1, by1], fill=kraft)
    d.rectangle([bx0, by1 - S * 0.045, bx1, by1], fill=kraft_dk)
    d.rectangle([bx0, by0, bx1, by0 + S * 0.018], fill=kraft_dk)  # inner rim shadow under the lid

    # 5) keyhole in the middle of the box front (dark), with a faint light outline
    kx, ky = S * 0.5, by0 + (by1 - by0) * 0.44
    kr = S * 0.062
    kh = [(kx - kr * 0.55, ky + kr * 0.4), (kx + kr * 0.55, ky + kr * 0.4), (kx + kr * 0.95, ky + kr * 2.55),
          (kx - kr * 0.95, ky + kr * 2.55)]
    keyc = (58, 16, 34)
    d.ellipse([kx - kr, ky - kr, kx + kr, ky + kr], fill=keyc)
    d.polygon(kh, fill=keyc)
    # small light dot inside the keyhole (something is in there)
    d.ellipse([kx - kr * 0.30, ky - kr * 0.30, kx + kr * 0.30, ky + kr * 0.30], fill=(255, 212, 0, 255))

    # 6) lid: tilted open, hinged at the box's top-right corner
    lid = rect(bx0 - over, by0 - lid_h, bx1 + over, by0)
    lid = [(x, y - S * 0.012) for x, y in lid]
    lid = rot(lid, bx1 + over, by0 - S * 0.012, 14)
    d.polygon(lid, fill=kraft_lt)
    # lid front edge (darker strip along its lower edge)
    edge = rect(bx0 - over, by0 - S * 0.035, bx1 + over, by0)
    edge = [(x, y - S * 0.012) for x, y in edge]
    edge = rot(edge, bx1 + over, by0 - S * 0.012, 14)
    d.polygon(edge, fill=kraft)
    return bg


def main():
    art = draw_art()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # (a) in-video avatar: circle mask + thin inner rim, transparent outside (same spec as ch1 profile.png)
    a = art.copy()
    d = ImageDraw.Draw(a, "RGBA")
    d.ellipse([S * 0.012, S * 0.012, S * 0.988, S * 0.988], outline=(255, 255, 255, 60), width=int(S * 0.012))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, S - 1, S - 1], fill=255)
    out = a.convert("RGBA")
    out.putalpha(mask)
    out = out.resize((1024, 1024), Image.LANCZOS)
    _atomic_save(out, OUT_DIR / "profile.png")

    # (b) YouTube channel profile upload: full square (YouTube crops it to a circle itself)
    sq = art.convert("RGB").resize((800, 800), Image.LANCZOS)
    _atomic_save(sq, OUT_DIR / "channel_profile_800.png")


def _atomic_save(im, path):
    tmp = path.with_name(path.stem + ".tmp.png")
    im.save(tmp)
    tmp.replace(path)
    print(path, im.size, im.mode)


main()
