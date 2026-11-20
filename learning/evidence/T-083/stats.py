# T-083 집계: python3 temp/T-083/stats.py  → temp/T-083/stats.txt (같은 입력이면 같은 결과, 임시 파일에 쓴 뒤 바꿔치기)
import json, os, re, sys, glob
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
sys.path.insert(0, 'temp/T-083'); sys.path.insert(0, 'temp/T-079/story'); sys.path.insert(0, 'temp/T-081')
import trig_data as T
import skel_data as SK
import src_data as SR

idx = json.load(open('temp/T-079/story/index.json'))
idx.sort(key=lambda r: (-r[4], r[0]))
TOP = [r[0] for r in idx[:50]]
REST = [r[0] for r in idx[50:]]
META = {r[0]: dict(ch=r[1], kind=('SHOP' if r[2] == 'SHOP' else 'GEN'), ratio=r[3], views=r[4], dur=r[5]) for r in idx}
INFO = json.load(open('temp/T-081/info_min.json'))
SKD = {d['id']: d for d in SK.V}
SRD = {d['id']: d for d in SR.V}
TD = {d['id']: d for d in T.V}
assert set(TD) == set(TOP), set(TD) ^ set(TOP)

out = []
def P(*a): out.append(' '.join(str(x) for x in a))
def pct(n, d): return f'{n}/{d}({round(100*n/d) if d else 0}%)'

def transcript(vid):
    t = open(f'temp/T-079/story/dossier/{vid}.md').read()
    m = re.search(r'## transcript.*?\n(.*?)\n## card', t, re.S)
    rows = []
    for l in (m.group(1) if m else '').splitlines():
        mm = re.match(r'\s*([\d.]+)\s+(.*)', l)
        if mm: rows.append((float(mm.group(1)), mm.group(2)))
    return rows

# ---------- 트리거 표(기존 태그 + 새 태그) ----------
def triggers(vid):
    """영상 하나의 트리거 집합 {코드: 첫 시각 또는 None}. 기존 태그는 skel_data에서."""
    d = SKD[vid]; t = TD[vid]; got = {}
    for code, sec, _ in t['trig']:
        if code not in got or (sec is not None and (got[code] is None or sec < got[code])): got[code] = sec
    if d['sp']: got['SOCIAL'] = None
    if d['au']: got['AUTH'] = t['au_t']
    if d['anc']: got['ANCHOR'] = None
    if d['fail']: got['LOSS'] = None
    for k in d['dev']:
        if k in ('SN', 'DV', 'AD', 'LV', 'QZ', 'PF', 'RF', 'DL', 'ES', 'NP', 'RQ', 'HC'): got['dev_' + k] = None
    sr = SRD.get(vid)
    if sr and any(s <= 10 and k in ('시연', '전후', '비교') for s, k in sr['ev']): got['PROOF10'] = None
    return got

LENS = dict(T.LENS)
LENS.update({'SOCIAL': ('K1', '사회적 증거(skel sp)'), 'AUTH': ('K1', '빌려온 권위(skel au)'), 'ANCHOR': ('OUR', '기준점 큰 숫자 먼저(skel anc)'),
             'LOSS': ('OUR', '실패의 대가·손실 회피(skel fail)'), 'PROOF10': ('K2', '10초 안 눈앞 증거 화면(시연·전후·비교, src ev)')})
for k, nm in {'SN': '기대 낮추기', 'DV': '의심 대변', 'AD': '덤 쌓기', 'LV': '의외의 사용층', 'QZ': '퀴즈', 'PF': '실수 개그', 'RF': '결과·반응 먼저',
              'DL': '정답 2단 지연', 'ES': '같은 모양 점층', 'NP': '가까운 인물 갈등', 'RQ': '인용 반응 대사', 'HC': '훅 회수'}.items():
    LENS['dev_' + k] = ('OUR', nm + '(skel dev)')

TR = {v: triggers(v) for v in TOP}
N = len(TOP)

def grp(vid, key):
    d = SKD[vid]; t = TD[vid]; m = META[vid]
    return dict(kind=m['kind'], fmt=d['fmt'], cat=t['cat'], topic=t['topic'], ch=m['ch'],
                issue=('이슈' if t['issue'] != '상시' else '상시'), issue6=t['issue'])[key]

P('# T-083 심리 트리거 집계 (조회수 상위 50개, temp/T-079/story/index.json 조회수 순)')
P('# 트리거 판독 [해석], 시각 [측정], 이슈 [공개]/[미확인]. 기존 태그는 T-079 skel_data.py, 화면 증거는 T-081 src_data.py.')
P()
P('## 0. 표본')
for key in ('kind', 'fmt', 'cat', 'topic', 'ch', 'issue6'):
    c = Counter(grp(v, key) for v in TOP)
    P(f'- {key}:', ', '.join(f'{k} {n}' for k, n in c.most_common()))
P()

P('## 1. 트리거별 영상 수 (상위 50개) — 렌즈 K1 첫 체크리스트 / K2 두 번째 자료 / OUR 기존')
cnt = Counter(k for v in TOP for k in TR[v])
for k in sorted(LENS, key=lambda k: (LENS[k][0], -cnt[k], k)):
    vids = [v for v in TOP if k in TR[v]]
    sh = Counter(META[v]['kind'] for v in vids); chs = Counter(META[v]['ch'] for v in vids)
    secs = sorted(TR[v][k] for v in vids if TR[v][k] is not None)
    med = secs[len(secs)//2] if secs else None
    P(f'- [{LENS[k][0]}] {k} {LENS[k][1]}: {pct(len(vids), N)} | SHOP {sh["SHOP"]} GEN {sh["GEN"]} | 채널 {len(chs)}개 '
      f'({", ".join(f"{c} {n}" for c, n in chs.most_common(3))}) | 첫 시각 중앙값 {med}')
P()

P('## 2. 교차표 — 트리거 × 묶음 (영상 수, 묶음 크기 대비)')
KEYS = ['NUDGE', 'DEFAULT', 'GUAR', 'PICK', 'NORM', 'SYS2', 'SOCIAL', 'AUTH', 'BETRAY', 'PRICEVAL', 'AUTHEN', 'SYMPT', 'RECIP', 'MISMATCH',
        'CUT', 'PROOF10', 'SCARCE', 'INGROUP', 'NATION', 'JUSTICE', 'INSIDER', 'ANCHOR', 'LOSS']
for key in ('kind', 'fmt', 'cat', 'topic', 'issue'):
    groups = Counter(grp(v, key) for v in TOP)
    names = [g for g, _ in groups.most_common()]
    P(f'### × {key}  (' + ', '.join(f'{g}={groups[g]}' for g in names) + ')')
    for k in KEYS:
        row = []
        for g in names:
            n = sum(1 for v in TOP if grp(v, key) == g and k in TR[v])
            row.append(f'{g} {n}')
        P(f'- {k}: ' + ' | '.join(row))
    P()

P('## 3. 같은 트리거, 포맷별 모양 (한 줄 모양 원문, trig_data)')
for k in ['DEFAULT', 'PRICEVAL', 'BETRAY', 'GUAR', 'NORM', 'SYS2', 'RECIP', 'MISMATCH', 'NUDGE', 'PICK', 'SYMPT', 'AUTHEN', 'CUT']:
    P(f'### {k}')
    for v in TOP:
        for code, sec, shape in TD[v]['trig']:
            if code == k:
                P(f'- {SKD[v]["fmt"]}/{META[v]["kind"]}/{META[v]["ch"]} {v} @{sec}: {shape}')
P()

P('## 4. 체크리스트 1 항목별 (상위 50개)')
c1 = Counter(TD[v]['c1'] for v in TOP)
P('- 1 주제 직격:', dict(c1))
intro = [v for v in TOP if transcript(v) and re.search(r'안녕|구독|채널 ?이름|입니다\.? ?오늘', transcript(v)[0][1])]
P('- 1 첫 문장 인사·자기소개(정규식 안녕|구독|입니다 오늘):', pct(len(intro), N), intro)
c2 = Counter(TD[v]['c2'] or '없음' for v in TOP); P('- 2 0~3초 대조:', dict(c2))
c3 = Counter(TD[v]['c3'] for v in TOP); P('- 3 정보 격차 종류:', dict(c3))
short_t = [v for v in TOP if len(re.sub(r'[^\w\s]', ' ', INFO[v]['title']).split()) <= 3]
P('- 3 업로드 제목 3어절 이하(화면 큰 글자 대용 [측정], 배너와 다를 수 있음):', pct(len(short_t), N), short_t)
turn3 = [v for v in TOP if SKD[v]['turn'] is not None and SKD[v]['turn'] <= 3.0]
P('- 4 기대 위반 3초 안(skel turn ≤ 3초):', pct(len(turn3), N), ' / 오디오는 듣지 않음 [미확인]')
you = {}
for v in TOP:
    rows = transcript(v)
    hits = [s for s, tx in rows if re.search(r'여러분|당신', tx)]
    if hits: you[v] = hits
P('- 5 "여러분·당신" 자막에 나옴:', pct(len(you), N), {v: you[v] for v in you})
P('- 5 시청자가 주인공(skel hero V):', pct(sum(1 for v in TOP if SKD[v]['hero'] == 'V'), N),
  Counter(SKD[v]['fmt'] for v in TOP if SKD[v]['hero'] == 'V'))
aut = [v for v in TOP if TD[v]['au_t'] is not None]
P('- 6 대본 안 권위:', pct(len(aut), N), '| 10초 안:', sum(1 for v in aut if TD[v]['au_t'] <= 10), '| 0초(훅 안):', sum(1 for v in aut if TD[v]['au_t'] == 0.0))
P('  권위 종류(skel au):', Counter(a for v in TOP for a in SKD[v]['au']))
P('- 8 안내자(skel guide):', Counter(SKD[v]['guide'] for v in TOP))
ser = [v for v in TOP if re.search(r'\d+ ?(편|탄|화)\b|다음 편|시리즈|2부', INFO[v]['title'] + ' '.join(tx for _, tx in transcript(v)))]
P('- 9 시리즈·다음 편:', pct(len(ser), N), ser)
P('- 9 첫 고리가 말로 안 닫힘(skel lc None):', [v for v in TOP if SKD[v]['lc'] is None])
cta = Counter(SKD[v]['cta'] for v in TOP); P('- 10 CTA(skel):', dict(cta))
desc_cred = [v for v in TOP if re.search(r'출처|토대|참고|풀영상|full', INFO[v].get('description') or '', re.I)]
P('- 11 설명란 출처·풀영상 언급:', pct(len(desc_cred), N), desc_cred)
P('- 11 화면 출처 표기(src cred):', [(v, SRD[v]['cred']) for v in TOP if SRD[v]['cred'] != 'none'])
own = Counter(); other = Counter()
for v in TOP:
    ty = SRD[v]['ty']; f = ty.count('F') / len(ty)
    (own if f >= 0.5 else other)[META[v]['kind']] += 1
P('- 12 채널 직접 촬영(F)이 절반 이상인 영상:', dict(own), '| 남의 화면 위주:', dict(other))
tyc = Counter(); tot = 0
for v in TOP:
    tyc.update(SRD[v]['ty']); tot += len(SRD[v]['ty'])
P('- 12 화면 초 비율(ty):', ', '.join(f'{k} {round(100*n/tot)}%' for k, n in tyc.most_common()))
P('- 12 로고·워터마크 그대로(src logo):', [(v, SRD[v]['logo']) for v in TOP if SRD[v]['logo'] != 'none'])
P('- 13 약속-갚기:', Counter(TD[v]['c13'] for v in TOP), [(v, TD[v]['c13']) for v in TOP if TD[v]['c13'] != 'ok'])
P()

P('## 5. 이슈 시기 (X-37)')
iss = Counter(TD[v]['issue'] for v in TOP); P('- 이슈 종류:', dict(iss))
for v in TOP:
    t = TD[v]
    if t['issue'] != '상시':
        P(f'- {v} {META[v]["ch"]} {SKD[v]["fmt"]} 게시 {INFO[v]["upload_date"]} | {t["issue"]} | 시차 {t["lag"]} | {t["inote"]} | {t["isrc"] or "출처 없음"}')
months = Counter(INFO[v]['upload_date'][4:6] for v in TOP); P('- 게시 월:', dict(sorted(months.items())))
years = Counter(INFO[v]['upload_date'][:4] for v in TOP); P('- 게시 연도:', dict(sorted(years.items())))
ich = Counter(META[v]['ch'] for v in TOP if TD[v]['issue'] != '상시'); P('- 이슈성 영상 채널:', dict(ich))
ifmt = Counter(SKD[v]['fmt'] for v in TOP if TD[v]['issue'] != '상시'); P('- 이슈성 영상 포맷:', dict(ifmt))
for g in ('이슈', '상시'):
    vs = [v for v in TOP if grp(v, 'issue') == g]
    ratios = sorted(META[v]['ratio'] for v in vs); views = sorted(META[v]['views'] for v in vs)
    P(f'- {g} {len(vs)}개: 배율 중앙값 {ratios[len(ratios)//2]} / 조회수 중앙값 {views[len(views)//2]} (채널 쏠림 큼, 비교 아님)')
P()

# ---------- 우리 대본 48개와 같은 정규식으로 비교 ----------
G = {'여러분': r'여러분|당신',
     '보증(평생·무조건·걱정 없이·초보)': r'평생|실패 ?없|무조건|걱정 ?없|안심|누구나|초보|하나면 끝|필요 ?없|안 불러',
     '규범(사람들·다들·나만 몰랐)': r'나만 몰랐|모르는 사람|다들|사람들|하는 사람|난리|줄 서|몰려',
     '희소(품절·단종·한정)': r'품절|단종|한정|못 구|못 산|동났|매진',
     '넛지(구매처·가격)': r'다이소|코스트코|쿠팡|편의점|올리브영|마트|약국|원짜리|원으로|원에',
     '디폴트(바꿨다·못 사겠·이것만)': r'이걸로 (결정|바꾸|정착)|못 사겠|만 먹게|이것만|부터 담|그만 사|대신 쓰|끊었|바꾸는 사람|무조건 여기',
     '댓글 요청': r'댓글|남겨|어떻게 생각|뭐가 맞|여러분은',
     '권위 낱말': r'연구|박사|교수|전문가|약사|의사|셰프|직원|업체|법원|특허|수상|년차|명장|원장|챔피언|반장|국세청',
     '최근 날짜(이번 달·올해·N월 N일)': r'이번 ?달|올해|최근|지난 ?\d+월|\d+월 ?\d+일|요즘'}
def scan(texts):
    c = Counter()
    for t in texts:
        for k, p in G.items():
            if re.search(p, t): c[k] += 1
    return c
ref_txt = {v: ' '.join(tx for _, tx in transcript(v)) for v in TOP}
rest_txt = {v: ' '.join(tx for _, tx in transcript(v)) for v in REST}
ours = []
for f in sorted(glob.glob('output/*/*/01_script.json')):
    d = json.load(open(f)); ours.append((f.split('/')[1], d.get('clean_tts_text', '')))
P('## 6. 같은 정규식으로 센 낱말 신호 — 레퍼런스 상위 50 / 나머지 22 / 우리 대본 48 [측정, 적게 셈]')
a, b, c = scan(ref_txt.values()), scan(rest_txt.values()), scan(t for _, t in ours)
for k in G:
    P(f'- {k}: 상위50 {pct(a[k], len(TOP))} | 나머지22 {pct(b[k], len(REST))} | 우리48 {pct(c[k], len(ours))}')
P('- 우리 계정별:')
for acct in sorted(set(x for x, _ in ours)):
    ts = [t for x, t in ours if x == acct]; cc = scan(ts)
    P(f'  {acct} ({len(ts)}): ' + ', '.join(f'{k.split("(")[0]} {cc[k]}' for k in G if cc[k]))
P()

P('## 7. 나머지 22개(손 태그 없음) — 결론을 바꾸는지 skel 태그로만 확인')
for k, f in [('SOCIAL', lambda d: bool(d['sp'])), ('AUTH', lambda d: bool(d['au'])), ('ANCHOR', lambda d: d['anc']), ('LOSS', lambda d: d['fail'])]:
    P(f'- {k}: 상위50 {pct(sum(1 for v in TOP if f(SKD[v])), 50)} | 나머지22 {pct(sum(1 for v in REST if f(SKD[v])), len(REST))}')
P('- 나머지 22 채널:', dict(Counter(META[v]['ch'] for v in REST)))
P('- 나머지 22 포맷:', dict(Counter(SKD[v]['fmt'] for v in REST)))

tmp = 'temp/T-083/stats.txt.tmp'
open(tmp, 'w').write('\n'.join(out) + '\n')
os.replace(tmp, 'temp/T-083/stats.txt')
print('wrote temp/T-083/stats.txt', len(out), 'lines')
