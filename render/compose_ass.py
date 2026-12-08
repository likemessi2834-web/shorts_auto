"""글자 레이어(T-16 #59): 상단 캡션 · 대사 자막(단어 보색 강조·팝인) · 모션 카드 → ASS 자막 파일(libass로 굽는다).

좌표는 1080x1920(PlayRes) 기준이라 draft(540x960)에서도 libass가 같은 비율로 줄인다.
줄바꿈은 Pillow 글꼴 너비로 미리 계산해 \\N을 넣는다(단어 강조 이벤트마다 줄 모양이 바뀌지 않게, 썸네일과 같은 규칙).
"""

from .templates import H, POP_TAG, W, ass_color, font_family, ink_on, load_font, title_bottom, wrap_words

OUTLINE = "#000000"


def ts(sec):
    cs = int(round(max(0.0, float(sec)) * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def esc(text):
    """ASS 특수 문자 무력화: 중괄호·역슬래시(\\N 등 해석 방지), 줄바꿈은 공백."""
    return (str(text).replace("\\", "＼").replace("{", "｛").replace("}", "｝")
            .replace("\r", " ").replace("\n", " "))


def _style(name, font, size, primary, outline_c, back, border_style, outline, shadow, align=5):
    family, bold = font_family(font)
    return (f"Style: {name},{family},{int(size)},{primary},{primary},{outline_c},{back},{-1 if bold else 0},0,0,0,"
            f"100,100,0,0,{border_style},{outline},{shadow},{align},0,0,0,1")


def header(preset, tpl):
    c, f = preset["colors"], preset["fonts"]
    t, cap, card = tpl["title"], tpl["caption"], tpl["card"]
    styles = [
        _style("Title", f["title"], t["size"], ass_color(c["title"]), ass_color(OUTLINE), ass_color(OUTLINE, 0xFF),
               1, t["outline"], 0, 2),
        _style("Caption", f["body"], cap["size"], ass_color(c["caption"]), ass_color(OUTLINE),
               ass_color(OUTLINE, 0x60), 1, cap["outline"], cap["shadow"]),
        _style("Card", f["title"], card["size"], ass_color(ink_on(c["accent"])), ass_color(c["accent"]),
               ass_color(OUTLINE, 0x80), 3, 18, 0, 7),
    ]
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2",
        "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding", *styles, "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"])


def event(start, end, style, text, layer=0):
    return f"Dialogue: {layer},{ts(start)},{ts(end)},{style},,0,0,0,,{text}"


def title_lines(text, font_name, size, max_w, max_lines):
    """상단 캡션 줄 목록과 글자 크기. max_lines를 넘으면 글자를 8%씩 줄인다(최소 60%)."""
    words = str(text).split() or [str(text)]
    s = float(size)
    while True:
        font = load_font(font_name, s)
        rows = [[words[i] for i in row] for row in wrap_words(words, font, max_w)]
        if len(rows) <= max_lines or s <= size * 0.6:
            return [" ".join(r) for r in rows], int(s)
        s *= 0.92


def top_caption(top, preset, tpl, box):
    t, c = tpl["title"], preset["colors"]
    rows, size = title_lines(top["text"], preset["fonts"]["title"], t["size"], t["max_w"], t["max_lines"])
    second = ass_color(c.get("title_second") or c["title"])
    body = "\\N".join(esc(r) if i == 0 else "{\\c" + second + "&}" + esc(r) for i, r in enumerate(rows))
    tag = f"{{\\an2\\pos({W // 2},{title_bottom(tpl, box)})" + (f"\\fs{size}" if size != t["size"] else "") + "}"
    return [event(top["start"], top["end"], "Title", tag + body, layer=2)]


def _words_for(cap, alignment):
    """자막 단어 수와 정렬 단어 수가 같으면 [{start, end}] (단어 보색 강조용), 아니면 None."""
    if not alignment or not cap.get("line"):
        return None
    row = next((r for r in alignment.get("lines", []) if r["id"] == cap["line"]), None)
    words = (row or {}).get("words") or []
    if len(words) != len(cap["text"].split()):
        return None
    return words


def caption_events(tl, preset, tpl, alignment, pop):
    """대사 자막: 말하는 단어만 보색. 첫 이벤트에 팝인. 반환 (이벤트, 단어 강조한 자막 수)."""
    cap_t, c = tpl["caption"], preset["colors"]
    font = load_font(preset["fonts"]["body"], cap_t["size"])
    accent, base = ass_color(c["accent"]), ass_color(c["caption"])
    pos = f"\\an5\\pos({W // 2},{cap_t['cy']})"
    out, highlighted = [], 0
    for cap in sorted(tl.get("captions", []), key=lambda x: x["start"]):
        words = cap["text"].split() or [cap["text"]]
        rows = wrap_words(words, font, cap_t["max_w"])
        s0, e0 = float(cap["start"]), float(cap["end"])
        if e0 <= s0:
            continue

        def render(hi=None):
            return "\\N".join(" ".join(
                ("{\\c" + accent + "&}" + esc(words[i]) + "{\\c" + base + "&}") if i == hi else esc(words[i])
                for i in row) for row in rows)

        timed = _words_for(cap, alignment)
        spans = []
        if timed:
            highlighted += 1
            starts = [min(max(float(w["start"]), s0), e0) for w in timed]
            if starts[0] - s0 > 0.01:
                spans.append((s0, starts[0], None))
            for i, st in enumerate(starts):
                en = starts[i + 1] if i + 1 < len(starts) else e0
                if en - st > 0.005:
                    spans.append((st, en, i))
        else:
            spans.append((s0, e0, None))
        for k, (st, en, hi) in enumerate(spans):
            tag = "{" + pos + (POP_TAG if pop and k == 0 else "") + "}"
            out.append(event(st, en, "Caption", tag + render(hi), layer=1))
    return out, highlighted


def card_events(cards, tpl, box):
    card = tpl["card"]
    pos = f"\\an7\\pos({box['x'] + card['dx']},{box['y'] + card['dy']})"
    return [event(cd["start"], cd["end"], "Card", "{" + pos + POP_TAG + "}" + esc(cd["text"]), layer=3) for cd in cards]


def build(tl, preset, tpl, plan, alignment, flags, box):
    """(ASS 문자열, 통계)."""
    events = []
    if plan["top_caption"]:
        events += top_caption(plan["top_caption"], preset, tpl, box)
    caps, highlighted = caption_events(tl, preset, tpl, alignment, flags.get("caption_pop"))
    events += caps
    events += card_events(plan["cards"], tpl, box)
    stats = {"captions": len(tl.get("captions", [])), "caption_events": len(caps),
             "word_highlight_captions": highlighted, "cards": len(plan["cards"])}
    return header(preset, tpl) + "\n" + "\n".join(events) + "\n", stats
