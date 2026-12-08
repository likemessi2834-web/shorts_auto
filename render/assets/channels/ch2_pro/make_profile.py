"""ch2 '프로의비밀템' 채널 프로필 이미지 (T-072a). 코드로 직접 그린 원본 디자인 (ch1·ch4 make_profile.py와 같은 방식).
컨셉: '프로의 앞치마 주머니 속 비밀템' - 현장 프로(요리사·청소부·인테리어 업자 등)가 입는 앞치마, 주머니에 꽂힌 도구 두 개 + 반짝임.
색: 보라 바탕(LayoutC 배지 연보라 205,185,255와 같은 계열) + 흰 앞치마 + 연보라 주머니 + 노랑·하늘색 손잡이(LayoutC 강조색).
    ch1 청록·노랑 돋보기, ch3 노랑·검정 쇼핑백, ch4 산호·적색 상자와 색·모양이 겹치지 않음.
출력:
  assets/channels/ch2_pro/profile.png              1024x1024, 원 밖 투명 (영상 속 아바타용, 아직 layouts.json에서 쓰지 않음)
  assets/channels/ch2_pro/channel_profile_800.png  800x800, 정사각 꽉 찬 그림 (유튜브 채널 프로필 업로드용)
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[3]  # assets/channels/ch2_pro/ -> project root
OUT_DIR = ROOT / "assets" / "channels" / "ch2_pro"
S = 2048  # supersample

APRON, APRON_DK = (252, 250, 255), (214, 204, 240)
POCKET, POCKET_DK = (205, 185, 255), (150, 120, 225)
YELLOW, CYAN = (255, 212, 0), (100, 220, 255)


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


def P(*pts):
    return [(x * S, y * S) for x, y in pts]


def star4(cx, cy, r_long, r_short):
    pts = []
    for k in range(8):
        ang = k * math.pi / 4
        r = r_long if k % 2 == 0 else r_short
        pts.append((cx + r * math.sin(ang), cy - r * math.cos(ang)))
    return pts


def apron_shape(dx=0.0, dy=0.0):
    """bib + skirt outline (fractions), shifted by (dx, dy)."""
    pts = [(0.385, 0.255), (0.615, 0.255), (0.625, 0.455), (0.690, 0.475), (0.725, 0.790),
           (0.705, 0.815), (0.295, 0.815), (0.275, 0.790), (0.310, 0.475), (0.375, 0.455)]
    return P(*[(x + dx, y + dy) for x, y in pts])


def draw_art():
    # 1) background: radial gradient violet -> deep indigo
    bg = Image.new("RGB", (S, S))
    px = bg.load()
    inner, outer = (138, 96, 236), (38, 16, 88)
    cx0, cy0 = S * 0.5, S * 0.42
    maxd = S * 0.80
    for y in range(S):
        for x in range(S):
            t = min(1.0, math.hypot(x - cx0, y - cy0) / maxd)
            px[x, y] = lerp(inner, outer, t ** 1.05)

    # 2) soft shadow of the apron
    sh = Image.new("L", (S, S), 0)
    sd = ImageDraw.Draw(sh)
    sd.polygon(apron_shape(0.018, 0.02), fill=130)
    sh = sh.filter(ImageFilter.GaussianBlur(S * 0.016))
    bg.paste((20, 6, 50), (0, 0), sh)
    d = ImageDraw.Draw(bg, "RGBA")

    # 3) neck strap (loop above the bib) + waist ties
    sw = int(S * 0.034)
    # straps rise from the bib corners and meet in a small round loop behind the neck (apron, not a bag handle)
    d.arc([S * 0.435, S * 0.105, S * 0.565, S * 0.235], start=180, end=360, fill=APRON, width=sw)
    d.line(P((0.400, 0.265), (0.4515, 0.170)), fill=APRON, width=sw)
    d.line(P((0.600, 0.265), (0.5485, 0.170)), fill=APRON, width=sw)
    tw = int(S * 0.036)
    d.line(P((0.33, 0.475), (0.215, 0.535)), fill=APRON, width=tw)
    d.line(P((0.67, 0.475), (0.785, 0.535)), fill=APRON, width=tw)
    for cx, cy in [(0.215, 0.535), (0.785, 0.535)]:
        r = tw / 2
        d.ellipse([cx * S - r, cy * S - r, cx * S + r, cy * S + r], fill=APRON)

    # 4) apron body
    d.polygon(apron_shape(), fill=APRON)
    # waist seam + side shading
    d.line(P((0.312, 0.470), (0.688, 0.470)), fill=APRON_DK, width=int(S * 0.016))
    d.polygon(P((0.690, 0.478), (0.725, 0.790), (0.705, 0.815), (0.665, 0.815), (0.655, 0.478)), fill=APRON_DK + (150,))

    # 5) tools sticking out of the pocket (drawn before the pocket so the pocket covers their base)
    # yellow-handled brush/spatula, tilted left
    d.line(P((0.455, 0.640), (0.405, 0.455)), fill=YELLOW, width=int(S * 0.052))
    d.ellipse(P((0.380, 0.430), (0.430, 0.480)), fill=YELLOW)
    d.line(P((0.448, 0.600), (0.416, 0.478)), fill=(255, 240, 150), width=int(S * 0.010))
    # cyan rounded handle, tilted right, a bit shorter
    d.line(P((0.545, 0.640), (0.585, 0.500)), fill=CYAN, width=int(S * 0.060))
    d.ellipse(P((0.555, 0.470), (0.615, 0.530)), fill=CYAN)
    d.line(P((0.553, 0.600), (0.578, 0.515)), fill=(200, 245, 255), width=int(S * 0.010))

    # 6) pocket (lavender) with a darker top hem and dashed stitch
    d.rounded_rectangle(P((0.355, 0.575), (0.645, 0.735)), radius=S * 0.03, fill=POCKET)
    d.rectangle(P((0.355, 0.575), (0.645, 0.603)), fill=POCKET_DK)
    y = 0.712 * S
    x = 0.38 * S
    while x < 0.62 * S:
        d.line([(x, y), (x + S * 0.018, y)], fill=(250, 245, 255), width=int(S * 0.007))
        x += S * 0.032

    # 7) sparkle: the 'secret' item glints
    d.polygon(star4(S * 0.665, S * 0.345, S * 0.075, S * 0.018), fill=YELLOW)
    d.polygon(star4(S * 0.665, S * 0.345, S * 0.045, S * 0.010), fill=(255, 248, 210))
    d.polygon(star4(S * 0.290, S * 0.330, S * 0.038, S * 0.009), fill=(255, 255, 255))
    return bg


def main():
    art = draw_art()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # (a) in-video avatar: circle mask + thin inner rim, transparent outside (same spec as ch1/ch4 profile.png)
    a = art.copy()
    d = ImageDraw.Draw(a, "RGBA")
    d.ellipse([S * 0.012, S * 0.012, S * 0.988, S * 0.988], outline=(255, 255, 255, 60), width=int(S * 0.012))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, S - 1, S - 1], fill=255)
    out = a.convert("RGBA")
    out.putalpha(mask)
    _atomic_save(out.resize((1024, 1024), Image.LANCZOS), OUT_DIR / "profile.png")

    # (b) YouTube channel profile upload: full square (YouTube crops it to a circle itself)
    _atomic_save(art.convert("RGB").resize((800, 800), Image.LANCZOS), OUT_DIR / "channel_profile_800.png")


def _atomic_save(im, path):
    tmp = path.with_name(path.stem + ".tmp.png")
    im.save(tmp)
    tmp.replace(path)
    print(path, im.size, im.mode)


main()
