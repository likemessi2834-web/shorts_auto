# T-082: 레퍼런스 72개(T-079 index)에서 제목·설명란·고정댓글·첫 문장을 뽑아 한 파일로. 읽기 전용(DB ro). 멱등: 같은 입력 → 같은 출력.
import json, sqlite3, os, re
R = '/home/user/shorts_auto'
idx = json.load(open(f'{R}/temp/T-079/story/index.json', encoding='utf-8'))
db = sqlite3.connect(f'file:{R}/data/shorts_db.sqlite?mode=ro', uri=True)
out = []
for vid, ch, cat, ratio, views, dur, src, card in sorted(idx, key=lambda x: x[0]):
    r = db.execute('select title, description, pinned_comment, comment_count, like_count from reference_shorts where video_id=?', (vid,)).fetchone()
    t, d, p, cc, lc = r if r else ('', '', '', None, None)
    lines = []
    for l in open(f'{R}/temp/T-079/story/dossier/{vid}.md', encoding='utf-8'):
        m = re.match(r'^\s*(\d+\.\d)\s(.*)$', l)
        if m: lines.append((float(m.group(1)), m.group(2)))
        if l.startswith('## card'): break
    out.append(dict(id=vid, ch=ch, cat=cat, ratio=ratio, views=views, dur=dur, src=src, title=t or '', desc=(d or '').strip(), pinned=(p or '').strip(), cc=cc, lines=lines))
tmp = f'{R}/temp/T-082/refs.json.tmp'
json.dump(out, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
os.replace(tmp, f'{R}/temp/T-082/refs.json')
with open(f'{R}/temp/T-082/refs_view.txt.tmp', 'w', encoding='utf-8') as f:
    for o in out:
        f.write(f"== {o['id']} | {o['ch']} | {o['cat']} | {o['ratio']} | {o['dur']}\n T: {o['title']}\n")
        f.write(' D1: ' + (o['desc'].splitlines()[0] if o['desc'] else '') + '\n')
        f.write(' P: ' + o['pinned'].replace('\n', ' / ')[:200] + '\n')
        for t, x in o['lines'][:3]:
            f.write(f'  {t:5.1f} {x}\n')
os.replace(f'{R}/temp/T-082/refs_view.txt.tmp', f'{R}/temp/T-082/refs_view.txt')
print(len(out))
