# T-082: 우리 대본 48개의 제목(⑦·②)·공식·첫 문장·4단계 이름을 한 줄씩. 읽기 전용, 멱등.
import json, glob, os
R = '/home/user/shorts_auto'
rows = []
for p in sorted(glob.glob(f'{R}/output/*/*/01_script.json')):
    d = json.load(open(p, encoding='utf-8'))
    acc = p.split('/')[-3]; folder = p.split('/')[-2]
    st = d.get('story_stages') or []
    s4 = [s.get('stage', '') for s in st if '4단계' in s.get('stage', '')]
    tts = d.get('clean_tts_text', '')
    first = tts.split('.')[0] if tts else ''
    meta = {}
    mp = os.path.join(os.path.dirname(p), 'meta.json')
    if os.path.exists(mp):
        meta = json.load(open(mp, encoding='utf-8'))
    rows.append(dict(acc=acc, folder=folder, up=d.get('upload_short_title', ''), banner=d.get('selected_banner_title', ''), formula=d.get('selected_formula', ''), first=first, s4=s4[0] if s4 else '', tts=tts))
json.dump(rows, open(f'{R}/temp/T-082/our.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
for r in rows:
    print(f"{r['acc']}|{r['folder'][:12]}|⑦{r['up']}|②{r['banner']}|{r['formula']}|첫:{r['first']}|{r['s4'][:40]}")
