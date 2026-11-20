# T-079: 영상별 자료 묶음(시각 포함 대본 + 카드 구간 요약) 만들기. 읽기 전용 재료 → temp/T-079/story/dossier/
import json, os, re, sqlite3, glob
R = '/home/user/shorts_auto'
OUT = f'{R}/temp/T-079/story/dossier'
os.makedirs(OUT, exist_ok=True)
tone = {}
for line in open(f'{R}/temp/T-072/tone_ids.txt', encoding='utf-8'):
    p = line.rstrip('\n').split('\t')
    if p and p[0]:
        tone[p[0]] = p
cards = {os.path.basename(f)[:-3] for f in glob.glob(f'{R}/learning/samples/*.md') if not os.path.basename(f).startswith('_')}
ids = sorted(set(tone) | cards)
db = sqlite3.connect(f'{R}/data/shorts_db.sqlite')
rows = []
for vid in ids:
    r = db.execute('select r.title,r.view_count,r.outlier_ratio,r.category_type,r.duration_sec,c.title,c.avg_views,c.avg_views_short from reference_shorts r left join channels c on r.channel_id=c.channel_id where r.video_id=?', (vid,)).fetchone()
    lines = []
    rawp = f'{R}/temp/T-072/tone/raw/{vid}.json'
    mp = f'{R}/learning/samples/_measure/{vid}.json'
    dur = None
    if os.path.exists(mp):
        m = json.load(open(mp, encoding='utf-8'))
        dur = (m.get('video') or {}).get('duration')
    if os.path.exists(rawp):
        src = 'yt-sub'
        for l in json.load(open(rawp, encoding='utf-8'))['lines']:
            lines.append((l['start'], l['text']))
    elif os.path.exists(mp):
        src = 'whisper'
        for s in (m.get('transcript') or {}).get('segments', []):
            lines.append((s['start'], s['text'].strip()))
    else:
        src = 'none'
    card = ''
    cp = f'{R}/learning/samples/{vid}.md'
    if os.path.exists(cp):
        txt = open(cp, encoding='utf-8').read()
        # 제목줄 + '2. 구간' + wow/surprise + 마무리 절만
        parts = [txt.splitlines()[0]]
        for pat in [r'## 2\. 구간.*?(?=\n## )', r'#+ [0-9-]+\.? ?wow point.*?(?=\n##)', r'## 4\. 시청자 단계.*?(?=\n## )', r'#+ [0-9-]+\.? ?클릭 유도 심리.*?(?=\n##)']:
            mm = re.search(pat, txt, re.S)
            if mm: parts.append(mm.group(0).strip())
        card = '\n\n'.join(parts)
    with open(f'{OUT}/{vid}.md', 'w', encoding='utf-8') as f:
        if r:
            f.write(f'# {vid} | {r[5]} | {r[3]} | ratio {r[2]} | views {r[1]} | dur_db {r[4]} dur_ff {dur}\n# title: {r[0]}\n')
        else:
            f.write(f'# {vid} | (DB 없음) | dur_ff {dur}\n')
        f.write(f'## transcript ({src})\n')
        for t, x in lines:
            f.write(f'{t:5.1f} {x}\n')
        f.write('\n## card\n' + card + '\n')
    rows.append((vid, r[5] if r else '', r[3] if r else '', r[2] if r else None, r[1] if r else None, dur or (r[4] if r else None), src, vid in cards))
json.dump(rows, open(f'{R}/temp/T-079/story/index.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
for x in sorted(rows, key=lambda x: -(x[3] or 0)):
    print(x)
