"""소재·제목 수집 CLI (T-06, FR-02). 후보는 media/inbox.json에 합친다(중복 제거).

  python download/materials.py import-capture <캡처.png ...> --kind datalab|advisor   # 데이터랩·어드바이저 화면 캡처
  python download/materials.py collect --sources ytdlp --url <롱폼 URL>
  python download/materials.py add-url <URL 또는 자유 명령>
  python download/materials.py import-advisor <파일.txt|.csv>                         # 화면 글자를 복사해 붙여 넣은 경우
  python download/materials.py list [--source naver_datalab]

외부 API는 YouTube Data API·Claude만 쓴다. 네이버 데이터랩·크리에이터 어드바이저는 사용자가 제작할 때 주는
화면 캡처를 Claude가 읽는다(2026-12-08 사용자 결정). 뉴스 RSS(news_rss)는 코드만 두고 기본 수집에서 뺐다 —
학습 단계에서 사용자에게 다시 묻는다. 소스 하나가 실패하거나 건너뛰어도 나머지는 계속한다.
"""
import argparse
import sys
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inbox  # noqa: E402
from sources import capture, creator_advisor, manual, news_rss, ytdlp  # noqa: E402

COLLECTORS = {
    "news_rss": news_rss.collect,  # 학습 단계에서 다시 결정(기본 수집 아님)
    "ytdlp": ytdlp.collect,
}


def say(msg: str) -> None:
    print(msg, flush=True)


def run_collect(names: List[str], inbox_path: Optional[Path], keywords: List[str], url: str = "") -> int:
    total_added = 0
    for name in names:
        fn = COLLECTORS.get(name)
        if not fn:
            say(f"[건너뜀] {name}: 알 수 없는 소스 (가능: {', '.join(COLLECTORS)})")
            continue
        try:
            cands, skip = fn(keywords=keywords, url=url)
        except Exception as e:  # 한 소스의 예기치 못한 오류가 전체를 멈추지 않게 한다
            say(f"[실패] {name}: {type(e).__name__}: {e}")
            continue
        if skip:
            say(f"[건너뜀] {name}: {skip}")
            continue
        added, dup = inbox.merge(cands, inbox_path)
        total_added += added
        say(f"[완료] {name}: 후보 {len(cands)}건 (신규 {added}, 중복 {dup})")
    return total_added


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="materials.py", description="소재·제목 수집 -> media/inbox.json")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="소스에서 자동 수집")
    c.add_argument("--sources", required=True, help="쉼표 구분: " + ",".join(COLLECTORS))
    c.add_argument("--keywords", default="", help="소스에 넘길 키워드(쉼표 구분)")
    c.add_argument("--url", default="", help="ytdlp 소스용 롱폼 URL")
    c.add_argument("--inbox", type=Path, default=None)
    a = sub.add_parser("add-url", help="URL·기사 URL·자유 명령 한 줄 투입")
    a.add_argument("text")
    a.add_argument("--inbox", type=Path, default=None)
    cap = sub.add_parser("import-capture", help="데이터랩·어드바이저 화면 캡처 이미지 가져오기(Claude가 읽음)")
    cap.add_argument("files", type=Path, nargs="+")
    cap.add_argument("--kind", required=True, choices=sorted(capture.KINDS))
    cap.add_argument("--inbox", type=Path, default=None)
    i = sub.add_parser("import-advisor", help="크리에이터 어드바이저 붙여넣기 텍스트/CSV 가져오기")
    i.add_argument("file", type=Path)
    i.add_argument("--inbox", type=Path, default=None)
    ls = sub.add_parser("list", help="인박스 목록")
    ls.add_argument("--source", default="")
    ls.add_argument("--inbox", type=Path, default=None)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "collect":
        kws = [k.strip() for k in args.keywords.split(",") if k.strip()]
        run_collect([s.strip() for s in args.sources.split(",") if s.strip()], args.inbox, kws, args.url)
    elif args.cmd == "add-url":
        try:
            cand = manual.from_input(args.text)
        except ValueError as e:
            say(f"[실패] {e}")
            return 1
        added, dup = inbox.merge([cand], args.inbox)
        say(f"[완료] manual: 신규 {added}, 중복 {dup} ({cand['raw']['kind']})")
    elif args.cmd == "import-capture":
        cands, skip = capture.import_captures(args.files, args.kind)
        if skip:
            say(f"[건너뜀] {args.kind} 캡처: {skip}")
            return 1
        added, dup = inbox.merge(cands, args.inbox)
        say(f"[완료] {cands[0]['source']} 캡처: 후보 {len(cands)}건 (신규 {added}, 중복 {dup})")
    elif args.cmd == "import-advisor":
        cands, skip = creator_advisor.import_file(args.file)
        if skip:
            say(f"[건너뜀] creator_advisor: {skip}")
            return 1
        added, dup = inbox.merge(cands, args.inbox)
        say(f"[완료] creator_advisor: 후보 {len(cands)}건 (신규 {added}, 중복 {dup})")
    elif args.cmd == "list":
        items = inbox.load(args.inbox)["items"]
        for it in items:
            if not args.source or it["source"] == args.source:
                say(f"{it['id']}  {it['source']:<15} {it['title']}")
        say(f"총 {len(items)}건")
    return 0


if __name__ == "__main__":
    sys.exit(main())
