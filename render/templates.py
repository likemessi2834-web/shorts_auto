"""렌더 템플릿 정본(T-16 #59): 채널 프리셋 template id → 9:16 화면 배치·글꼴·인코딩·연출 상수.

모든 좌표는 1080x1920 기준이다(draft는 배율만 곱한다). 상단 캡션·보색 바는 영상 칸 위에 붙는다(title_bottom). 프리셋 색·글꼴은 config/channels.json이 정본이고,
여기에는 template id마다 '어디에 무엇을 얼마나 크게' 둘지만 둔다. 나중에 config/로 옮길 수 있게 한 곳에 모았다.

  white-card  흰 바탕 + 상단 캡션 + 테두리 있는 영상 카드(좌우 여백 60) + 카드 아래 자막
  dark-wide   프리셋 배경색 + 상단 캡션 + 화면 폭 가득한 영상 띠 + 띠 아래 자막
  dark-news   검정 뉴스형: 큰 헤드라인(둘째 줄 title_second) + 보색 밑줄 바 + 영상 띠 + 자막
"""

from .autoclip_signals import DEFAULTS as AUTOCLIP_DEFAULTS
from .common import ROOT

W, H, FPS = 1080, 1920, 30
FONTS_DIR = ROOT / "render" / "assets" / "fonts"
CHANNEL_ASSETS = ROOT / "render" / "assets" / "channels"

# 인코딩: full = 업로드용, draft = 스튜디오 미리보기(540x960, ultrafast)
ENCODE = {
    "full": {"scale": 1.0, "preset": "veryfast", "crf": 20},
    "draft": {"scale": 0.5, "preset": "ultrafast", "crf": 30},
}
AUDIO = {"codec": "aac", "bitrate": "160k", "rate": 48000, "channels": 2}

# docs/05 Safe Crop: 원본 확대 배율(원본 폭 / 크롭 폭) 상한. autoclip(T-15)과 같은 값을 쓴다.
SAFE_CROP_CAP = float(AUTOCLIP_DEFAULTS["zoom_cap"])

# 움직임 상수(docs/04 §1 B, §4)
PUNCH_RAMP_S = 0.08            # 펀치인: 이 시간 안에 목표 배율까지 당긴다
PUNCH_DEFAULT_PCT = 20         # params.scale_pct 없을 때(docs/04 15~25%)
BOUNCE_AMP, BOUNCE_LEN_S = 0.04, 0.2   # 화면 효과 '팝인·스케일 바운스': 자막이 바뀔 때 4% 튀었다 안착
BOUNCE_MAX = 40                # 바운스 개수 상한(zoompan 식 길이 제한)
KENBURNS_PCT, KENBURNS_S = 0.08, 2.0   # 정지 이미지·차트형: 첫 2초 100→108% 미세 줌인(docs/04 §4)
POP_TAG = r"\fscx70\fscy70\t(0,90,\fscx112\fscy112)\t(90,170,\fscx100\fscy100)"  # 자막 팝인(ASS)

TEMPLATES = {
    "white-card": {
        "title": {"gap": 60, "size": 92, "max_w": 940, "max_lines": 3, "outline": 0},
        "video": {"x": 60, "w": 960, "cy": 1010, "h_min": 540, "h_max": 820,
                  "frame": {"color": "#DDDDDD", "px": 8}},
        "caption": {"cy": 1530, "size": 70, "max_w": 920, "outline": 6, "shadow": 2},
        "card": {"dx": 28, "dy": 28, "size": 96},
        "bar": None,
    },
    "dark-wide": {
        "title": {"gap": 64, "size": 96, "max_w": 960, "max_lines": 3, "outline": 0},
        "video": {"x": 0, "w": 1080, "cy": 1010, "h_min": 608, "h_max": 860, "frame": None},
        "caption": {"cy": 1560, "size": 72, "max_w": 940, "outline": 6, "shadow": 2},
        "card": {"dx": 36, "dy": 30, "size": 100},
        "bar": None,
    },
    "dark-news": {
        "title": {"gap": 76, "size": 100, "max_w": 980, "max_lines": 3, "outline": 0},
        "video": {"x": 0, "w": 1080, "cy": 1020, "h_min": 608, "h_max": 820, "frame": None},
        "caption": {"cy": 1560, "size": 74, "max_w": 940, "outline": 7, "shadow": 0},
        "card": {"dx": 36, "dy": 30, "size": 104},
        "bar": {"x": 60, "dy": 26, "w": 960, "h": 12},   # 헤드라인 밑 보색 바(제목 기준선 아래 dy)
    },
}

# 썸네일(Pillow): 세로 1080x1920 + 가로 1280x720
THUMB = {"title_size": 112, "wide": (1280, 720), "wide_panel": 0.48, "wide_title_size": 76}


class TemplateError(ValueError):
    pass


def get_template(template_id):
    try:
        return TEMPLATES[template_id]
    except KeyError:
        raise TemplateError(f"알 수 없는 렌더 템플릿 {template_id!r} (render/templates.py TEMPLATES: "
                            f"{', '.join(TEMPLATES)}) — channels.json 프리셋 template을 고치거나 템플릿을 추가") from None


def font_file(name):
    """channels.json fonts 값(예: Pretendard-Bold) → OTF 경로."""
    path = FONTS_DIR / f"{name}.otf"
    if not path.is_file():
        raise TemplateError(f"글꼴 파일 없음: {path}")
    return path


def font_family(name):
    """ASS Fontname·Bold: 'Pretendard-Bold' → ('Pretendard', True)."""
    family, _, weight = name.partition("-")
    return family, weight.lower() in ("bold", "extrabold", "black", "semibold")


def even(v):
    return max(2, int(round(v)) // 2 * 2)


def rgb(hex_color):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def ass_color(hex_color, alpha=0):
    r, g, b = rgb(hex_color)
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def ff_color(hex_color):
    return "0x" + hex_color.lstrip("#").upper()


def ink_on(hex_color):
    """배경색 위에 읽히는 글자색(밝으면 검정, 어두우면 흰색)."""
    r, g, b = rgb(hex_color)
    return "#111111" if 0.299 * r + 0.587 * g + 0.114 * b > 150 else "#FFFFFF"


def fit_video(src_w, src_h, box, extra_zoom=1.0, cap=SAFE_CROP_CAP):
    """원본(src_w x src_h)을 영상 칸(box: w, h_min~h_max)에 맞추는 크롭과 칸 높이.

    - 원본이 칸보다 세로로 길면 폭은 그대로 두고 위아래만 잘라 h_max에 맞춘다(배율 1.0).
    - 가로로 너무 넓으면 h_min까지 좌우를 자르되, (자른 배율 × 펀치인·바운스 최대 배율)이 cap을 넘지 않게 한다.
      그래도 h_min에 못 미치면 칸 높이를 줄인다(과잉 확대 대신 낮은 칸, docs/05 Safe Crop).
    반환: {crop_w, crop_h, crop_x, crop_y, h, base_zoom, max_zoom, capped}
    """
    w, a_s = box["w"], src_w / src_h
    base_cap = max(1.0, cap / max(extra_zoom, 1.0))
    h_full = w / a_s
    capped = False
    if h_full >= box["h_max"]:
        h, crop_w, crop_h, zoom = box["h_max"], src_w, src_w * box["h_max"] / w, 1.0
    elif h_full >= box["h_min"]:
        h, crop_w, crop_h, zoom = h_full, src_w, src_h, 1.0
    else:
        zoom = a_s / (w / box["h_min"])
        if zoom > base_cap:
            zoom, capped = base_cap, True
        crop_w, crop_h = src_w / zoom, src_h
        h = w / (crop_w / crop_h)
    crop_w, crop_h = even(min(crop_w, src_w)), even(min(crop_h, src_h))
    return {"crop_w": crop_w, "crop_h": crop_h, "crop_x": (src_w - crop_w) // 2, "crop_y": (src_h - crop_h) // 2,
            "h": even(h), "base_zoom": round(zoom, 3), "max_zoom": round(zoom * extra_zoom, 3), "capped": capped}


def video_box(tpl, h):
    """칸 높이 h일 때 영상 좌상단·크기 {x, y, w, h} (cy 중심)."""
    v = tpl["video"]
    return {"x": v["x"], "y": even(v["cy"] - h / 2), "w": v["w"], "h": h}


def title_bottom(tpl, box):
    """상단 캡션 아래 기준선 = 영상 칸 위 gap(영상 비율이 바뀌어도 제목이 영상에 붙어 있다)."""
    return box["y"] - tpl["title"]["gap"]


def bar_rect(tpl, box):
    """dark-news 보색 바 {x, y, w, h}. 없는 템플릿이면 None."""
    b = tpl.get("bar")
    return None if not b else {"x": b["x"], "y": title_bottom(tpl, box) + b["dy"], "w": b["w"], "h": b["h"]}


def wrap_words(words, font, max_w):
    """단어 목록을 max_w(px) 안에 들어가게 줄로 나눈다(Pillow 글꼴 너비). [[단어 index, ...], ...]."""
    lines, cur = [], []
    for i, word in enumerate(words):
        trial = " ".join(words[j] for j in cur + [i])
        if cur and font.getlength(trial) > max_w:
            lines.append(cur)
            cur = []
        cur.append(i)
    if cur:
        lines.append(cur)
    return lines


def load_font(name, size):
    from PIL import ImageFont
    return ImageFont.truetype(str(font_file(name)), int(size))


def channel_image(account_code):
    """채널 프로필 이미지(영상 소스가 없을 때 대체 화면). 없으면 None."""
    p = CHANNEL_ASSETS / account_code / "profile.png"
    return p if p.is_file() else None

