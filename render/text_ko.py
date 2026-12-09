"""한국어 TTS 입력 정규화 (이슈 #65): 숫자·단위·기호·영문 약어를 읽는 소리로 바꾼다.

자막과 타임라인에는 원문을 그대로 두고, TTS 엔진에 넘기는 문장만 바꾼다(render/tts.py synthesize_line).
순수 re, 표준 라이브러리만 쓴다. 규칙은 사례표 69개(render/test_text_ko.py)로 고정한다.
"""

import re

SINO = ("영", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구")
NATIVE_1 = ("", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉")
NATIVE_10 = ("", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔")

# 영문 약어, 단위, 발음 치환 사전
ABBR = {"TV": "티브이", "USB": "유에스비", "CU": "씨유", "GS": "지에스", "LED": "엘이디", "SNS": "에스엔에스", "AI": "에이아이"}
UNITS = {"kcal": "킬로칼로리", "ml": "밀리리터", "kg": "킬로그램", "km": "킬로미터", "cm": "센티미터", "mm": "밀리미터", "g": "그램", "℃": "도", "%": "퍼센트"}
PRON = {"편의점": "펴니점"}  # 숫자로는 못 고치는 실측 오독(견위점) → 소리 나는 대로
ATTACH_SINO = {"등", "위", "월", "일"}  # 숫자에 붙여 읽는 한자어 단위(일등, 일위, 구월, 구일). 위는 실측 19/20 vs 띄움 16/20
NATIVE_UNITS = "번째|켤레|마리|가지|개|명|병|판|번|시|살|권|잔"
SINO_UNITS = "인분|위|등|원|년|월|일|분|초|층|회|점"
NUM = r"\d+(?:,\d+)*"
MEASURE = "kcal|ml|kg|km|cm|mm|g"


def _under_10000(n: int) -> str:
    """1~9999 한자어 수 변환 (천·백·십 앞의 1 생략)."""
    out = []
    for unit, div in (("천", 1000), ("백", 100), ("십", 10)):
        d, n = divmod(n, div)
        if d:
            out.append(unit if d == 1 else SINO[d] + unit)
    if n:
        out.append(SINO[n])
    return "".join(out)


def int_to_sino(n: int) -> str:
    """정수를 한자어 수로 변환 (만·천·백·십 앞의 1 생략)."""
    if n == 0:
        return "영"
    parts = []
    for unit, div in (("조", 10**12), ("억", 10**8), ("만", 10**4)):
        q, n = divmod(n, div)
        if q:
            parts.append(unit if (q == 1 and unit == "만") else _under_10000(q) + unit)
    if n:
        parts.append(_under_10000(n))
    return " ".join(parts)


def int_to_native(n: int) -> str:
    """1~99 고유어 관형형 수 변환 (20→스무)."""
    if n == 20:
        return "스무"
    t, o = divmod(n, 10)
    return NATIVE_10[t] + NATIVE_1[o]


def _num(s: str) -> int:
    return int(s.replace(",", ""))


def _symbols(text: str) -> str:
    """1+1, ~, /, x, + 같은 기호."""
    text = re.sub(r"(?<!\d)1\s*\+\s*1(?!\d)", "원 플러스 원", text)
    text = re.sub(r"(\d)\s*~\s*(\d)", r"\1에서 \2", text)
    # 숫자(단위) 뒤 / 숫자 → 당 (100g/250kcal)
    text = re.sub(rf"({NUM}(?:\.\d+)?\s*(?:{MEASURE}|℃|%)?)\s*/\s*(?=\d)", r"\1당 ", text, flags=re.I)
    # 글자 사이 / → 띄어 읽기 (온/오프라인)
    text = re.sub(r"(?<=[가-힣A-Za-z])\s*/\s*(?=[가-힣A-Za-z])", " ", text)
    text = re.sub(r"(?:(?<=\s)|(?<=\d))[x×](?=\s|\d)", " 곱하기 ", text)
    return re.sub(r"\s*\+\s*", " 플러스 ", text)


def _decimals(text: str) -> str:
    """소수: 소수점 아래는 한 자리씩 (0.05 → 영 점 영오), 뒤따르는 단위도 함께 읽는다."""
    pat = rf"({NUM})\.(\d+)\s*(?:({MEASURE})(?![A-Za-z])|(℃|%|{SINO_UNITS}))?"

    def repl(m: re.Match) -> str:
        base = f"{int_to_sino(_num(m.group(1)))} 점 {''.join(SINO[int(c)] for c in m.group(2))}"
        u = m.group(3) or m.group(4)
        if not u:
            return base
        u_ko = UNITS.get(u.lower(), u)
        return f"{base}{u_ko}" if u in ATTACH_SINO else f"{base} {u_ko}"
    return re.sub(pat, repl, text, flags=re.I)


def _native_count(m: re.Match) -> str:
    """고유어 단위명사: 99 이하 고유어, 100 이상 한자어. '시간'은 12 이하만 고유어(24시간→이십사 시간)."""
    n, u = _num(m.group(1)), m.group(2)
    if u == "시" and m.group(3):  # 시간
        u = "시간"
        native = 1 <= n <= 12
    else:
        native = 1 <= n <= 99
    return f"{int_to_native(n) if native else int_to_sino(n)} {u}"


def normalize_ko(text: str) -> str:
    """한국어 TTS 입력용 숫자·단위·기호·약어 정규화."""
    for src, dst in PRON.items():
        text = text.replace(src, dst)
    text = _symbols(text)

    # 영문 약어 치환 (숫자보다 먼저: GS25 → 지에스25 → 지에스이십오)
    abbr_pat = r"(?<![A-Za-z])(" + "|".join(ABBR) + r")(?![A-Za-z])"
    text = re.sub(abbr_pat, lambda m: ABBR[m.group(1)], text)

    # 예외 월 (6월→유월, 10월→시월)
    text = re.sub(r"(?<!\d)6월", "유월", text)
    text = re.sub(r"(?<!\d)10월", "시월", text)

    text = _decimals(text)

    # 숫자 + 영문/기호 단위
    unit_pat = rf"({NUM})\s*(?:({MEASURE})(?![A-Za-z])|(℃|%))"
    text = re.sub(unit_pat, lambda m: f"{int_to_sino(_num(m.group(1)))} {UNITS[(m.group(2) or m.group(3)).lower()]}",
                  text, flags=re.I)

    # 숫자 + 만/천/백 (앞의 1 생략)
    text = re.sub(rf"({NUM})(만|천|백)",
                  lambda m: m.group(2) if _num(m.group(1)) == 1 else int_to_sino(_num(m.group(1))) + m.group(2), text)

    # 숫자 + 고유어 단위명사 ('시' 뒤의 '간'은 그룹 3)
    text = re.sub(rf"({NUM})\s*({NATIVE_UNITS})(?:(?<=시)(간))?", _native_count, text)

    # 숫자 + 한자어 단위 (위·원·분 등은 띄어쓰기, 등·월·일은 붙여쓰기)
    def sino_unit(m: re.Match) -> str:
        n, u = _num(m.group(1)), m.group(2)
        return f"{int_to_sino(n)}{u}" if u in ATTACH_SINO else f"{int_to_sino(n)} {u}"
    text = re.sub(rf"({NUM})\s*({SINO_UNITS})", sino_unit, text)

    # 남은 정수 변환
    text = re.sub(NUM, lambda m: int_to_sino(_num(m.group(0))), text)
    return re.sub(r"\s{2,}", " ", text).strip()
