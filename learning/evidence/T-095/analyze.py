# T-095 분석: sfx json + 카드 메타(소재군·뼈대·화자·상위/비교) → 요약 표(근거 파일). 같은 입력 -> 같은 출력.
import json, csv, glob, os, statistics as st
from pathlib import Path
R = Path('/home/user/shorts_auto'); S = R/'temp/T-095/sfx'
CAT = {'life':'생활·청소','beauty':'뷰티','food':'음식','tech':'테크','biz':'기업·인물 사건','kids':'육아','pet':'반려동물','fashion':'패션'}
def tags(cat):
    p = R/f'learning/evidence/T-084/{cat}/structure_tags.tsv'
    if not p.exists(): return {}
    rows = list(csv.DictReader(open(p), delimiter='\t'))
    return {r.get('id') or r.get('video_id'): r for r in rows}
def grp(cat):
    p = R/f'learning/evidence/T-084/{cat}/meta.tsv'
    if not p.exists(): return {}
    out = {}
    for r in csv.DictReader(open(p), delimiter='\t'):
        g = r.get('grp') or r.get('군') or ''
        out[r.get('id') or r.get('video_id')] = ('상위' if str(g).startswith(('T','상')) else '비교') if g else ''
    return out
rows = []
for cat in list(CAT) + ['top72']:
    tg, gp = (tags(cat), grp(cat)) if cat != 'top72' else ({}, {})
    for f in sorted(glob.glob(str(S/cat/'*.json'))):
        d = json.load(open(f)); vid = d['id']; t = tg.get(vid, {})
        sk = t.get('F3') or t.get('주뼈대') or t.get('skeleton') or ''
        spk = t.get('축1') or t.get('화자') or t.get('axis1') or ''
        b, x = d['bgm'], d['sfx']
        rows.append({'cat': CAT.get(cat, '상위72'), 'id': vid, 'grp': gp.get(vid, ''), 'F3': sk, '화자': spk, 'dur': d['dur'],
                     'bgm_on_speech': b['nonvocal_on_during_speech'], 'bgm_under_db': b['under_speech_db_median'], 'drums_on': b['drums_on_ratio'],
                     'sfx_per10': x['per_10s'], 'sfx_n': x['count'], 'first3': x['first_3s'], 'at0': x['at_0s'],
                     **{f'k_{k}': x['kinds'].get(k, 0) for k in ['틱·팝(짧은 딸깍)', '슉·바람(잡음성)', '띵·차임(음 높이 있는 소리)', '쿵·임팩트(낮은 소리)', '기타']},
                     'near_cut': x['near_cut'], 'near_cut_chance': x['near_cut_chance'], 'near_cap': x['near_caption'], 'near_cap_chance': x['near_caption_chance']})
keys = list(rows[0].keys())
with open(R/'temp/T-095/sfx_rows.tsv', 'w') as fo:
    w = csv.DictWriter(fo, keys, delimiter='\t'); w.writeheader(); w.writerows(rows)
def med(v): v = [x for x in v if x is not None]; return round(st.median(v), 2) if v else None
def summ(sel, name):
    if not sel: return
    bg = [r for r in sel if (r['bgm_on_speech'] or 0) >= 0.8]
    print(f"{name:14s} n={len(sel):3d} | 배경음 말 밑 80%+ {len(bg)}/{len(sel)} 말밑세기 {med([r['bgm_under_db'] for r in sel])}dB 드럼 {med([r['drums_on'] for r in sel])} | 효과음 10초당 중앙 {med([r['sfx_per10'] for r in sel])} (p25 {round(sorted(r['sfx_per10'] for r in sel)[len(sel)//4],2)} p75 {round(sorted(r['sfx_per10'] for r in sel)[3*len(sel)//4],2)}) 틱 {med([r['k_틱·팝(짧은 딸깍)']/r['dur']*10 for r in sel])} 슉 {med([r['k_슉·바람(잡음성)']/r['dur']*10 for r in sel])} 띵 {med([r['k_띵·차임(음 높이 있는 소리)']/r['dur']*10 for r in sel])} | 0초 {sum(r['at0'] for r in sel)} | 컷 겹침 {med([r['near_cut'] for r in sel])} vs 우연 {med([r['near_cut_chance'] for r in sel])} | 자막 겹침 {med([r['near_cap'] for r in sel])} vs 우연 {med([r['near_cap_chance'] for r in sel])}")
summ(rows, '전체')
for c in list(CAT.values()) + ['상위72']: summ([r for r in rows if r['cat'] == c], c)
for g in ['상위', '비교']: summ([r for r in rows if r['grp'] == g], g)
for sk in sorted({r['F3'] for r in rows if r['F3']}): summ([r for r in rows if r['F3'] == sk], 'F3 ' + sk)
