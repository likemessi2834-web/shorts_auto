# T-083 외부 심리 마케팅 쇼츠 30편 집계: python3 temp/T-083/ext_stats.py → temp/T-083/ext_stats.txt
# 같은 입력이면 같은 결과. 임시 파일에 쓴 뒤 바꿔치기한다.
# 공식 판정 기준(ext_data.py f 칸, 붙여 넣은 글의 종합 공식 1~5):
#  1 = 0~3초에 일상 사물·브랜드 + 비밀·속임수 말이 둘 다 Y / 하나만 또는 3초 뒤 P / 없음 N
#  2 = 10초 안에 실제 증거 화면(거리 실험·현장·실물 시연·자료 화면·실제 광고·예시 클립) Y / 말·칠판 예시뿐 P / 없음 N
#  3 = 끝 반전·끝 말 끊기·첫 장면 회귀 Y / 늦은 피크(80%~)·시리즈 예고·결과 반전 뒤 교훈 등 약한 고리 P / 없음 N
#  4 = 소재가 비합리적 인식(격조·안심·정체성·가치 착시) Y / 다른 편향이 중심 P / 없음 N
#  5 = 상대가 스스로 움직이게 하는 화법·장치(상호성·자율·반박 유도·역심리) Y / 일부 P / 없음 N
import json, os, sys, statistics
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ext_data as D

META = json.load(open(os.path.join(HERE, 'ext', 'meta.json')))
V = D.V
assert len(V) == 30 and len({v['id'] for v in V}) == 30
assert {v['id'] for v in V} == set(META), set(META) ^ {v['id'] for v in V}
GRPS = ['A', 'B', 'C', 'D']
GN = {'A': '소비자 심리', 'B': '브랜드', 'C': '세일즈', 'D': '숏폼 제작'}

out = []
def P(*a): out.append(' '.join(str(x) for x in a))
def med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 1) if xs else None
def cnt(c): return ', '.join(f'{k} {n}' for k, n in sorted(c.items(), key=lambda kv: (-kv[1], str(kv[0]))))
def short(i): return i[:4]

for v in V:
    m = META[v['id']]
    v['dur'] = m['duration']; v['views'] = m['view_count']; v['date'] = m['upload_date']; v['ch'] = m['channel']

P('# T-083 외부 30편 집계 (ext_data.py 손 판독 + ext/meta.json)')
P()
P('## 1. 묶음별 기본값 [공개: meta.json]')
for g in GRPS + ['ALL']:
    vs = V if g == 'ALL' else [v for v in V if v['grp'] == g]
    P(f'- {g} {GN.get(g, "전체")}: {len(vs)}편 / 조회수 중앙 {int(med([v["views"] for v in vs])):,} / 길이 중앙 {med([v["dur"] for v in vs])}초 / '
      f'게시 {min(v["date"] for v in vs)[:4]}~{max(v["date"] for v in vs)[:4]} / 채널 {len({v["ch"] for v in vs})}')
chc = Counter(v['ch'] for v in V)
P(f'- 2편 이상 채널: {", ".join(f"{k} {n}" for k, n in chc.most_common() if n > 1)}')
P(f'- 발화 언어: {cnt(Counter(v["lang"] for v in V))}')

P()
P('## 2. 포맷·화자')
for g in GRPS:
    vs = [v for v in V if v['grp'] == g]
    P(f'- {g}: 포맷 {cnt(Counter(v["fmt"] for v in vs))} | 화자 {cnt(Counter(v["spk"] for v in vs))} | 거리·매장 장면 {sum(v["street"] for v in vs)}')
P(f'- 전체 화자: {cnt(Counter(v["spk"] for v in V))}')
face = [v for v in V if v['spk'] in ('출연', '출연VO')]
P(f'- 출연자 얼굴이 나오는 영상 {len(face)}/30, 얼굴 없는 내레이션(VO) {sum(v["spk"]=="VO" for v in V)}/30: '
  + ', '.join(f'{short(v["id"])}({v["fmt"]})' for v in V if v['spk'] == 'VO'))
P(f'- 거리·매장 인터뷰·실험: {sum(v["street"] for v in V)}/30 — ' + ', '.join(f'{short(v["id"])}({v["ch"]})' for v in V if v['street']))

P()
P('## 3. 붙여 넣은 글의 트리거 주장 검증 [자막·화면]')
allc = [(v, c) for v in V for c in v['claims']]
P(f'- 주장 {len(allc)}개: {cnt(Counter(c[1] for _, c in allc))}')
for g in GRPS:
    cs = [c for v in V if v['grp'] == g for c in v['claims']]
    P(f'  - {g}: {len(cs)}개, {cnt(Counter(c[1] for c in cs))}')
P('- 부분·없음 목록:')
for v, c in allc:
    if c[1] != '확인':
        P(f'  - {short(v["id"])} {c[0]} → {c[1]}: {c[2]}')

P()
P('## 4. 종합 공식 1~5를 30편 자신이 따르나 (Y/P/N/?)')
FN = ['1 0~2초 일상 사물+배신감', '2 10초 안 눈앞 증거', '3 자이가르닉·끝 반전', '4 비합리적 인식', '5 스스로 설득']
for k in range(5):
    c = Counter(v['f'][k] for v in V)
    byg = ' '.join(f'{g}:{sum(1 for v in V if v["grp"]==g and v["f"][k]=="Y")}/{sum(1 for v in V if v["grp"]==g)}' for g in GRPS)
    ys = ', '.join(short(v['id']) for v in V if v['f'][k] == 'Y')
    P(f'- {FN[k]}: Y {c["Y"]} · P {c["P"]} · N {c["N"]}' + (f' · ? {c["?"]}' if c['?'] else '') + f' | Y 묶음별 {byg} | Y = {ys}')
P(f'- 다섯 공식 중 Y 개수 분포: {cnt(Counter(sum(f == "Y" for f in v["f"]) for v in V))} (개수 → 영상 수)')

P()
P('## 5. 시간 뼈대 (초 [측정/관찰], % = 길이 대비)')
def pct(t, d): return None if t is None else round(100 * t / d)
for g in GRPS + ['ALL']:
    vs = V if g == 'ALL' else [v for v in V if v['grp'] == g]
    P(f'- {g}: 길이 {med([v["dur"] for v in vs])}초 / 첫 꺾기 {med([v["turn"] for v in vs])}초({med([pct(v["turn"], v["dur"]) for v in vs])}%) / '
      f'피크 {med([v["peak"] for v in vs])}초({med([pct(v["peak"], v["dur"]) for v in vs])}%) / 꺾기·피크 없음(목록) {sum(v["peak"] is None for v in vs)}')
P(f'- 피크가 마지막 20% 안: {sum(1 for v in V if v["peak"] is not None and pct(v["peak"], v["dur"]) >= 80)}/{sum(v["peak"] is not None for v in V)} — '
  + ', '.join(short(v['id']) for v in V if v['peak'] is not None and pct(v['peak'], v['dur']) >= 80))

P()
P('## 6. 0~3초 훅 종류 [해석]')
for g in GRPS:
    P(f'- {g}: {cnt(Counter(v["hk"] for v in V if v["grp"] == g))}')

P()
P('## 7. 증거 [관찰]')
ev = Counter(t for v in V for t, _ in v['ev'])
P(f'- 종류(번): {cnt(ev)}')
P(f'- 증거 없음: {", ".join(short(v["id"]) for v in V if not v["ev"])}')
P(f'- 10초 안 첫 증거가 있는 영상: {sum(1 for v in V if v["ev"] and min(s for _, s in v["ev"]) <= 10)}/30')
for g in GRPS:
    vs = [v for v in V if v['grp'] == g and v['ev']]
    P(f'  - {g}: 첫 증거 초 중앙 {med([min(s for _, s in v["ev"]) for v in vs])}, 영상당 증거 수 중앙 {med([len(v["ev"]) for v in V if v["grp"] == g])}')
real = {'거리실험', '현장체험', '실물시연', '자료화면', '실제광고', '성분표'}
P(f'- 실물·현장 증거(거리실험·현장체험·실물시연·자료화면·실제광고·성분표)가 있는 영상: {sum(1 for v in V if any(t in real for t, _ in v["ev"]))}/30 '
  f'(A {sum(1 for v in V if v["grp"]=="A" and any(t in real for t, _ in v["ev"]))}/11)')

P()
P('## 8. 끝 종류 [해석]')
for g in GRPS:
    P(f'- {g}: {cnt(Counter(v["endk"] for v in V if v["grp"] == g))}')
P(f'- 전체: {cnt(Counter(v["endk"] for v in V))}')

P()
P('## 9. 화면 모양 [관찰]')
for lang in ['ko', 'en']:
    vs = [v for v in V if v['lang'] == lang]
    P(f'- 발화 {lang} {len(vs)}편: 상단 고정 제목 Y {sum(v["top"]=="Y" for v in vs)} · 처음만 {sum(v["top"]=="early" for v in vs)} · 없음 {sum(v["top"]=="N" for v in vs)} | 자막 {cnt(Counter(v["cap"] for v in vs))}')
vs = [v for v in V if v['lang'] not in ('ko', 'en')]
P(f'- 기타({", ".join(short(v["id"])+":"+v["lang"] for v in vs)}): 상단 고정 {sum(v["top"]=="Y" for v in vs)} | 자막 {cnt(Counter(v["cap"] for v in vs))}')
P(f'- 한국어 채널 6편(말 없는 OQQx 포함): 상단 고정 제목 {sum(1 for v in V if v["ch"] in ("잡지식꾼","썰플","라이프해커,자청","보름달군","Huddlers","비전 마케터, 루카스") and v["top"]=="Y")}/6')
for g in GRPS:
    P(f'- {g}: 10초당 화면 바뀜 중앙 {med([v["cut"] for v in V if v["grp"] == g])} (대략)')
P(f'- 화자별 10초당 화면 바뀜 중앙: ' + ', '.join(f'{s} {med([v["cut"] for v in V if v["spk"] == s])}' for s in sorted({v["spk"] for v in V})))

P()
P('## 10. 심리 용어를 이름으로 말하나 [자막·화면]')
for lang in ['ko', 'en', 'hi', '-']:
    vs = [v for v in V if v['lang'] == lang]
    if vs:
        P(f'- {lang}: {sum(v["term"] for v in vs)}/{len(vs)} — ' + ', '.join(short(v['id']) for v in vs if v['term']))
P(f'- 묶음별: ' + ' '.join(f'{g} {sum(v["term"] for v in V if v["grp"]==g)}/{sum(v["grp"]==g for v in V)}' for g in GRPS))

P()
P('## 11. 우리 쪽으로 옮겨지나 [해석]')
P(f'- 전체: {cnt(Counter(v["tr"] for v in V))}')
for k in ['ok', 'part', 'no', 'meta']:
    P(f'  - {k}: ' + ', '.join(f'{short(v["id"])}({v["fmt"]}/{v["spk"]})' for v in V if v['tr'] == k))
P(f'- 가장 가까운 우리 포맷: {cnt(Counter(v["ours"] for v in V))}')

P()
P('## 12. 글에 없던 장치(extra) 이름')
ex = Counter(e[0] for v in V for e in v['extra'])
P(f'- {cnt(ex)}')

tmp = os.path.join(HERE, 'ext_stats.txt.tmp')
with open(tmp, 'w') as f:
    f.write('\n'.join(out) + '\n')
os.replace(tmp, os.path.join(HERE, 'ext_stats.txt'))
print('\n'.join(out))
