"""자동 자막 VTT -> 겹침 제거한 (시각, 텍스트) 줄 목록. 사용: python vtt2txt.py <subs_dir> <out_dir>"""
import json, re, sys, pathlib, html
TS = r'(\d\d):(\d\d):(\d\d)\.(\d\d\d)'
def sec(h, m, s, ms): return int(h)*3600+int(m)*60+int(s)+int(ms)/1000
def parse(path):
    txt = path.read_text(encoding='utf-8')
    cues = re.split(r'\n\n+', txt)
    out, last = [], None
    for c in cues:
        m = re.search(TS + r' --> ' + TS, c)
        if not m: continue
        st, en = sec(*m.groups()[:4]), sec(*m.groups()[4:])
        lines = [l for l in c.split('\n')[1:] if l.strip()]
        if not lines: continue
        ln = lines[-1]
        plain = html.unescape(re.sub(r'<[^>]+>', '', ln)).strip()
        if not plain or plain == last: continue
        if len(lines) >= 2 and html.unescape(re.sub(r'<[^>]+>', '', lines[0])).strip() == plain: continue
        out.append({'start': round(st, 2), 'end': round(en, 2), 'text': plain})
        last = plain
    return out
if __name__ == '__main__':
    src, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    dst.mkdir(parents=True, exist_ok=True)
    for p in sorted(src.glob('*.ko.vtt')):
        vid = p.name[:-7]
        lines = parse(p)
        orig = src / f'{vid}.ko-orig.vtt'
        same = orig.exists() and orig.read_bytes() == p.read_bytes()
        (dst / f'{vid}.json').write_text(json.dumps({'id': vid, 'orig_same': same, 'lines': lines}, ensure_ascii=False, indent=1), encoding='utf-8')
        print(vid, len(lines), 'orig_same' if same else 'ORIG_DIFF')
