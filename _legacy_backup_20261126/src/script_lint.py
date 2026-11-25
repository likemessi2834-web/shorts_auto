"""대본 읽기 쉬움 점검(R-44, DEC-080, FD-0043·FD-0044).

사용: python src/script_lint.py <출력 폴더 또는 01_script.json> [...]
결과: 문장마다 '확인 필요' 후보를 찍는다. 형태소 분석기 없이 규칙으로 찾으므로 **후보**다.
대본 작성자는 후보마다 고치거나(권장) 맥락상 괜찮은 이유를 점검표 11에 적는다.

찾는 것
- A 짝 단어 멀리 떼기(강제 R-44 ②): 첫 주어·주제 표지(은/는/이/가) 앞에 어절이 5개 이상,
  또는 연도가 주어 앞에 이름·직함과 함께 몰린 문장, 또는 14어절 이상 긴 문장.
- B 설명 문장 사물 의인화(강제 R-44 ①): 주어 뒤에 사람·동물이 하는 동사가 오는 문장.
  주어가 사람인지 사물인지는 사람이 판단한다(후보만 찍음). 감탄·농담 의인화는 허용.
"""
import json
import re
import sys
from pathlib import Path

SUBJ = re.compile(r"^(?!그런데$|근데$|이건$|그건$|저건$|이게$|그게$)[가-힣A-Za-z0-9]+(은|는|이|가)$")
YEAR = re.compile(r"(\d{3,4}\s*년|[천구팔칠육오사삼이일백십]+\s*년)")
# 사람·동물이 주로 하는 동사 줄기 (FD-0043 판독 예와 대본 스킬 예에서 뽑음, 늘려 가며 쓴다)
HUMAN_VERBS = ["알아내", "알아냄", "알아채", "생각하", "말하", "말해", "불렀", "부르", "지켜 주", "지켜 줌",
               "해결해 주", "해결해 줌", "도와주", "도와 주", "빠져나와", "빠져나오", "원하", "좋아하", "싫어하",
               "기억하", "찾아내", "결심", "삼키", "삼킴", "살아남", "선택하", "고민하", "알려 주", "알려 줌",
               "속삭", "외치", "울부짖", "참아", "버티", "포기하", "꿈꾸", "노리", "만든 거"]


def sentences(text: str):
    parts = re.split(r"(?<=[.?!])\s+|\n+", text)
    return [p.strip() for p in parts if p.strip()]


ADVERBS = {"게다가", "지금은", "오늘은", "요즘은", "처음엔", "처음은", "원래는", "사실은", "결국은", "이번엔", "이번에는",
           "그때는", "요즘엔", "지금도", "그런데", "근데", "이건", "그건", "저건", "이게", "그게", "저게", "그래서", "아니"}
LONG_SENT = 14  # 어절. 우리 12편 판독(FD-0044)에서 걸린 문장 대부분이 이 길이 이상


ENDINGS = ("을", "를", "이", "가", "은", "는", "에", "의", "도", "로", "과", "와", "만", "서", "고", "면", "데", "다", "요",
           "음", "임", "함", "거", "게", "지", "며", "까", "냄", "봄", "됨", "짐", "줌", "엔", "랑", "께", "처럼", "까지", "부터")
NOT_SUBJ_SUFFIX = ("올라가", "내려가", "들어가", "따라가", "돌아가", "넘게가", "나가서", "다가서")
NOT_SUBJ_EXACT = {"나가", "다가", "가다가", "하다가"}
BOUND = ("거", "것", "다음", "데", "덴", "때", "수", "줄", "척", "뒤", "중", "듯", "만큼", "대로", "편")
NUMLIKE = re.compile(r"^(\d|[천백십구팔칠육오사삼이일]+\s*(년|개|명|번|배|살))")


def _has_year(ws):
    """'1974년', '천구백칠십사 년'(띄어 씀) 모두 연도로 본다."""
    j = " ".join(ws)
    return bool(re.search(r"(\d{3,4}\s*년|[천구팔칠육오사삼이일백십]{3,}\s*년)", j))


def _batchim(ch: str) -> bool:
    return "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0


def _is_subject(w, i):
    t = w[i]
    if t in ADVERBS or len(t) < 2 or not SUBJ.match(t) or t.endswith(NOT_SUBJ_SUFFIX) or t in NOT_SUBJ_EXACT:
        return False
    prev, last = t[-2], t[-1]
    # 조사 모양 규칙: 이·은은 받침 뒤, 가·는은 받침 없는 글자 뒤 ('리바이'의 '이'는 조사가 아님)
    if last in "이은" and not _batchim(prev):
        return False
    if last == "가" and _batchim(prev):
        return False
    nxt = w[i + 1] if i + 1 < len(w) else ""
    # '덮은 다음', '있는 거', '넣는 덴지'처럼 의존명사 앞의 관형형
    if last in "은는" and nxt.startswith(BOUND):
        return False
    # '검은 줄', '작은 주머니는', '쓰는 접착제'처럼 뒤 낱말을 꾸미는 말(관형형)은 주어가 아니다
    # 줄기가 3글자 이상('쓰리엠은', '컵라면은')이면 명사 + 주제 표지로 본다(관형형 줄기는 보통 1~2글자: 쓰는·덮은·나오는)
    if last in "은는" and len(t) - 1 < 3 and nxt and not NUMLIKE.match(nxt) and (SUBJ.match(nxt) or not nxt.endswith(ENDINGS)):
        return False
    return True


def check_sentence(s: str):
    w = re.sub(r"[^\w\s]", " ", s).split()
    out = []
    idx = next((i for i in range(len(w)) if _is_subject(w, i)), None)
    if idx is not None:
        if idx >= 5:
            out.append(("A", f"주어 '{w[idx]}' 앞 꾸밈 {idx}어절"))
        elif idx >= 2 and _has_year(w[:idx]):
            out.append(("A", f"연도 + 이름·직함이 주어 '{w[idx]}' 앞에 몰림"))
        tail = " ".join(w[idx + 1:])
        hv = [v for v in HUMAN_VERBS if v in tail]
        if hv:
            out.append(("B", f"주어 '{w[idx]}' + 사람 동사 '{hv[0]}' — 주어가 사물이면 고칠 것"))
    if len(w) >= LONG_SENT and not any(k == "A" for k, _ in out):
        out.append(("A", f"긴 문장 {len(w)}어절 — 짝 단어가 멀어지기 쉬움, 나눌 수 있는지"))
    return out


def lint(script_path: Path):
    s = json.loads(script_path.read_text(encoding="utf-8"))
    text = s.get("clean_tts_text") or " ".join(c.get("text", "") for c in s.get("caption_chunks", []) if isinstance(c, dict))
    rows = []
    for sent in sentences(text):
        for kind, why in check_sentence(sent):
            rows.append({"kind": kind, "sentence": sent, "why": why})
    return rows


def main(args):
    total = 0
    for a in args:
        p = Path(a)
        p = p / "01_script.json" if p.is_dir() else p
        rows = lint(p)
        total += len(rows)
        na = sum(r["kind"] == "A" for r in rows)
        nb = sum(r["kind"] == "B" for r in rows)
        print(f"== {p.parent.name}: A(멀리 떼기) {na} · B(의인화 후보) {nb}")
        for r in rows:
            print(f"  [{r['kind']}] {r['why']}\n      {r['sentence']}")
    return total


if __name__ == "__main__":
    main(sys.argv[1:])
