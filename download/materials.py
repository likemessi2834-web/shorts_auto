"""소재·제목 수집 CLI (T-06, FR-02). 후보는 media/inbox.json에 합친다(중복 제거).

  python download/materials.py collect --sources news_rss,naver_datalab [--keywords 키워드,키워드] [--inbox PATH]
  python download/materials.py collect --sources ytdlp --url <롱폼 URL>
  python download/materials.py add-url <URL 또는 자유 명령>
  python download/materials.py import-advisor <파일.txt|.csv>
  python download/materials.py list [--source news_rss]

소스 하나가 실패하거나 건너뛰어도 나머지는 계속한다. 외부 API는 YouTube Data API·Claude만 쓰는 것이 원칙이며
네이버 데이터랩은 키가 없으면 건너뛴다.
"""
import argparse
import sys
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inbox  # noqa: E402
from sources import creator_advisor, manual, naver_datalab, news_rss, ytdlp  # noqa: E402

COLLECTORS = {
    "news_rss": news_rss.collect,
    "naver_datalab": naver_datalab.collect,
    "creator_advisor": creator_advisor.collect,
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
    c.add_argument("--sources", default="news_rss,naver_datalab", help="쉼표 구분: " + ",".join(COLLECTORS))
    c.add_argument("--keywords", default="", help="데이터랩 조회 키워드(쉼표 구분)")
    c.add_argument("--url", default="", help="ytdlp 소스용 롱폼 URL")
    c.add_argument("--inbox", type=Path, default=None)
    a = sub.add_parser("add-url", help="URL·기사 URL·자유 명령 한 줄 투입")
    a.add_argument("text")
    a.add_argument("--inbox", type=Path, default=None)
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
