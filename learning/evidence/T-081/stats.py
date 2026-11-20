# T-081 소스 분석 집계. 입력: src_data.py(레퍼런스 72개 판독) + T-079 skel_data(포맷·피크) + index.json + cuts/
#                      + output/*/*/03_timeline.json·02_words.json(우리 48개).
# 출력: stats.txt (UTF-8). 다시 돌려도 같은 값(멱등). 사용: python3 temp/T-081/stats.py
import json, glob, os, re, sys, statistics as st
from collections import Counter, defaultdict

D = os.path.dirname(os.path.abspath(__file__))
R = os.path.abspath(os.path.join(D, '..', '..'))
sys.path.insert(0, D)
sys.path.insert(0, os.path.join(R, 'temp', 'T-079', 'story'))
from src_data import V as SRC
from skel_data import V as SKEL

SK = {v['id']: v for v in SKEL}
IDX = {r[0]: r for r in json.load(open(os.path.join(R, 'temp/T-079/story/index.json'), encoding='utf-8'))}
out = []
def p(*a): out.append(' '.join(str(x) for x in a))
def med(x): return round(st.median(x), 1) if x else None
def medr(x): return st.median(x) if x else 0
def pct(a, b): return f'{round(100*a/b)}%' if b else '-'

TYPE = dict(B='방송', N='뉴스', A='공식광고', O='공식채널', U='개인영상', C='캡처', F='직접촬영', P='사진', I='그림',
            T='글자카드', G='AI', H='옛기록', X='불명')
STILL = set('PICTH')          # 정지 화면 계열(사진·그림·캡처·글자·옛 사진)
MOVE = set('BNAOUF')          # 움직이는 영상 계열
CHN = {'01년생 코인러': '짤한줌', '다이어트 레시피 택배': '다이어트', '서로디 lody': '서로디', '방구석 친구들': '방구석',
       '발명킹밥테일': '발명킹', '손민수식당': '손민수'}

def fmt2(v):
    sk = SK[v['id']]; ch = IDX[v['id']][1]; f = sk['fmt']
    if ch == '따봉햄찌': return '썰B 사건(따봉)'
    if ch == '원정상' or f == '썰재연': return '썰C 재연·캡처(원정상·짤한줌)'
    if f == '썰': return '썰A SHOP 비하인드(선물가게·방구석)'
    if f == '인물': return '인물(P)'
    return f

def runs(s):
    r = []; prev = None
    for ch in s:
        if ch == prev: r[-1] += 1
        else: r.append(1); prev = ch
    return r

def cuts(vid):
    t = open(os.path.join(D, 'cuts', vid + '.txt')).read().split()
    return [float(x) for x in t]

rows = []
for v in SRC:
    vid = v['id']; ty, src, md = v['ty'], v['src'], v['md']; n = len(ty)
    sk = SK[vid]; r = IDX[vid]
    peak = sk.get('peak')
    rr = runs(src)
    c = cuts(vid)
    ev = v['ev']
    near = [e for e in ev if peak is not None and abs(e[0] - peak) <= 3]
    tyc = Counter(ty); mdc = Counter(md)
    own = tyc['F'] / n
    if own >= 0.7: mode = '직접 촬영'
    elif v['nsrc'] == 1 or (max(Counter(src).values()) / n >= 0.7 and not set(ty) <= STILL): mode = '원본 한 편 위주'
    else: mode = '여러 소스 편집'
    rows.append(dict(id=vid, ch=CHN.get(r[1], r[1]), cat=r[2], ratio=r[3], fmt=fmt2(v), n=n, tyc=tyc, mdc=mdc,
                     nscene=len(set(src)), sw=len(rr) - 1, runmed=st.median(rr), runmax=max(rr) / n,
                     still=sum(tyc[k] for k in STILL) / n, own=own, mode=mode,
                     ev=len(ev), evk=[e[1] for e in ev], near=len(near) > 0, peak=peak,
                     ff=ty[0], ffmd=md[0], first3=ty[:3], lay=v['lay'], box=v['box'], cred=v['cred'].split(':')[0],
                     burn=v['burn'], logo=v['logo'], era=v['era'], aud=v['aud'], ncut=len(c), asl=n / (len(c) + 1)))

p('# T-081 소스 분석 집계 (stats.py 출력, 다시 돌려도 같은 값)')
p('# 1칸 = 1초 시트 칸 [관찰]. 종류·일치 나누기는 [해석]. 컷 수 = ffmpeg scene>0.3 [측정, 틀 있는 화면은 적게 잡힘].')
p(f'영상 {len(rows)}개, 칸 합계 {sum(x["n"] for x in rows)}초')
p()

def block(title, rs):
    T = sum(x['n'] for x in rs)
    ty = Counter(); mdc = Counter()
    for x in rs: ty.update(x['tyc']); mdc.update(x['mdc'])
    p(f'## {title}  (영상 {len(rs)}, 채널 {len(set(x["ch"] for x in rs))}, 총 {T}초)')
    p('  길이 중앙', med([x['n'] for x in rs]), '초 | 장면 묶음 수 중앙', med([x['nscene'] for x in rs]),
      '| 묶음 바뀜(10초당) 중앙', med([10 * x['sw'] / x['n'] for x in rs]),
      '| 한 묶음 연속 칸 중앙(직접 촬영은 한 글자라 비교 안 됨)', med([x['runmed'] for x in rs]), '초 | 가장 긴 묶음 비율 중앙', pct(medr([x['runmax'] for x in rs]), 1))
    p('  컷(scene>0.3) 중앙', med([x['ncut'] for x in rs]), '| ASL 중앙', med([x['asl'] for x in rs]), '초 [측정, 적게 잡힘]')
    p('  소스 종류(초 비율):', ', '.join(f'{TYPE[k]} {pct(c, T)}' for k, c in ty.most_common()))
    p('  정지 화면(사진·그림·캡처·글자·옛 사진) 비율', pct(sum(ty[k] for k in STILL), T),
      '| 만드는 방식:', dict(Counter(x['mode'] for x in rs)))
    p('  말-화면 일치(초 비율):', ', '.join(f'{k} {pct(c, T)}' for k, c in mdc.most_common()), '(D 대상 직접, R 본인이 말함, M 분위기, Y 상징·밈, T 글자 카드)')
    p('  증거 화면 영상당 중앙', med([x['ev'] for x in rs]), '| 피크 ±3초 안 증거 있음', f'{sum(x["near"] for x in rs)}/{sum(1 for x in rs if x["peak"] is not None)}',
      '| 종류:', dict(Counter(k for x in rs for k in x['evk']).most_common(6)))
    p('  0초 화면 종류:', dict(Counter(TYPE[x['ff']] for x in rs)), '| 0초 일치:', dict(Counter(x['ffmd'] for x in rs)))
    p('  틀:', dict(Counter(x['lay'] for x in rs)), '| 놓는 방식:', dict(Counter(x['box'] for x in rs)),
      '| 출처 표기:', dict(Counter(x['cred'] for x in rs)), '| 박힌 글자:', dict(Counter(x['burn'] for x in rs)),
      '| 로고·워터마크:', dict(Counter(x['logo'] for x in rs)), '| 시기:', dict(Counter(x['era'] for x in rs)),
      '| 원본 소리 추정:', dict(Counter(x['aud'] for x in rs)))
    p()

block('전체', rows)
p('# 포맷별')
for f in sorted(set(x['fmt'] for x in rows), key=lambda f: -sum(1 for x in rows if x['fmt'] == f)):
    block(f, [x for x in rows if x['fmt'] == f])
p('# SHOP / GENERAL')
for c in ('SHOP', 'GENERAL'):
    block(c, [x for x in rows if x['cat'] == c])
p('# 만드는 방식별')
for m in ('여러 소스 편집', '원본 한 편 위주', '직접 촬영'):
    block(m, [x for x in rows if x['mode'] == m])

# 같은 채널 안 1위 대 나머지
p('# 같은 채널 안 배율 1위 대 나머지 중앙값 (2개 이상 채널) [해석 집계, 생존자 편향]')
keys = [('D+R(대상 직접)', lambda x: (x['mdc']['D'] + x['mdc']['R']) / x['n']), ('M+Y(분위기·상징)', lambda x: (x['mdc']['M'] + x['mdc']['Y']) / x['n']),
        ('정지 화면', lambda x: x['still']), ('묶음 바뀜/10초', lambda x: 10 * x['sw'] / x['n']), ('증거 수', lambda x: x['ev']),
        ('피크 근처 증거', lambda x: 1.0 if x['near'] else 0.0)]
tally = {k: Counter() for k, _ in keys}
bych = defaultdict(list)
for x in rows: bych[x['ch']].append(x)
for ch, rs in sorted(bych.items(), key=lambda kv: -len(kv[1])):
    if len(rs) < 2: continue
    rs = sorted(rs, key=lambda x: -x['ratio']); top, rest = rs[0], rs[1:]
    line = [f'{ch}({len(rs)}) 1위 {top["id"]} x{top["ratio"]}:']
    for k, fn in keys:
        a = fn(top); b = st.median([fn(y) for y in rest])
        s = '더 많음' if a > b + 1e-9 else ('같음' if abs(a - b) <= 1e-9 else '더 적음')
        tally[k][s] += 1
        line.append(f'{k} {round(a, 2)} vs {round(b, 2)}')
    p('  ' + ' | '.join(line))
p('  합계:', {k: dict(v) for k, v in tally.items()})
p()

# 영상별 한 줄
p('# 영상별 (id 채널 포맷 길이 | 묶음수 바뀜 | 종류 상위 | D+R% M+Y% | 증거수 피크근처 | 0초 | 출처)')
for x in sorted(rows, key=lambda x: (x['fmt'], -x['ratio'])):
    top = '/'.join(f'{TYPE[k]}{c}' for k, c in x['tyc'].most_common(3))
    dr = (x['mdc']['D'] + x['mdc']['R']) / x['n']; my = (x['mdc']['M'] + x['mdc']['Y']) / x['n']
    p(f'  {x["id"]} {x["ch"]} {x["fmt"]} {x["n"]}초 | {x["nscene"]} {x["sw"]} | {top} | {pct(dr, 1)} {pct(my, 1)} | {x["ev"]} {"Y" if x["near"] else "-"} | {TYPE[x["ff"]]} | {x["cred"]}')
p()



# 자리(영상 길이의 앞·가운데·뒤 1/3)별 분포 [관찰 집계]
p('# 자리별: 말-화면 일치·소스 종류가 앞/가운데/뒤 1/3에 몇 초씩 (포맷별)')
SV = {v['id']: v for v in SRC}
for f in sorted(set(x['fmt'] for x in rows)):
    pos = defaultdict(lambda: [0, 0, 0])
    evp = []
    for x in [x for x in rows if x['fmt'] == f]:
        v = SV[x['id']]; n = x['n']
        for i in range(n):
            t = min(2, 3 * i // n)
            pos['md' + v['md'][i]][t] += 1; pos['ty' + v['ty'][i]][t] += 1
        evp += [round(100 * e[0] / n) for e in v['ev']]
    show = [k for k in sorted(pos) if sum(pos[k]) >= 8]
    p(f'  {f}: ' + ' | '.join(f'{k[2:] if k.startswith("md") else TYPE[k[2:]]}({"말" if k.startswith("md") else "종류"}) {pos[k][0]}/{pos[k][1]}/{pos[k][2]}' for k in show))
    p(f'    증거 화면 위치(%) 중앙 {med(evp)} · 앞1/3 {sum(1 for e in evp if e < 33)} 가운데 {sum(1 for e in evp if 33 <= e < 67)} 뒤 {sum(1 for e in evp if e >= 67)}')
p()

# 학습 카드의 ASL(PySceneDetect·육안, T-025a·T-047) — 읽기만 함 [측정/관찰, 카드마다 방법 다름]
def card_asl(vid):
    f = os.path.join(R, 'learning', 'samples', vid + '.md')
    if not os.path.exists(f): return None
    for line in open(f, encoding='utf-8'):
        if 'ASL' in line and '|' in line and '컷' in line:
            m = re.search(r'육안[^|]*?ASL 약 ([0-9.]+)', line) or re.search(r'ASL 약 ([0-9.]+)', line) or re.search(r'컷\s*/\s*(?:ASL\s*)?([0-9.]+)\s*초', line)
            if m: return float(m.group(1))
    return None
p('# 학습 카드 ASL(초) 포맷별 중앙값 — 카드가 있는 영상만')
for f in sorted(set(x['fmt'] for x in rows)):
    a = [card_asl(x['id']) for x in rows if x['fmt'] == f]; a = [y for y in a if y]
    p(f'  {f}: {len(a)}개, ASL 중앙 {med(a)}초 → 10초당 컷 약 {round(10 / st.median(a), 1) if a else "-"}')
a = [card_asl(x['id']) for x in rows]; a = [y for y in a if y]
p(f'  전체: {len(a)}개, ASL 중앙 {round(st.median(a), 2)}초')
p()

# ------------------------------------------------------------------ 우리 영상
CAT = [  # (정규식, 분류) — 채널 이름으로 나눈 것 [해석]. 맨 위부터 먼저 맞는 것.
    (r'News|뉴스|YTN|연합|MBN|KNN|채널A|동아일보|머니투데이|서울경제|Bloomberg|Yahoo Finance|KWWL|Cleveland|크랩', '뉴스'),
    (r'옛날뉴우스|British Path|OVR|Old Videos|Click Americana|Library of Congress|National Archives|Ball State|MICROFILM|Estate Sales|wwi4', '옛기록'),
    (r'KBS|MBC|EBS|SBS|엠뚜루|HowItsMade|Discovery|채널26', '방송'),
    (r'LANEIGE|AMOREPACIFIC|adAmore|Aesop|JUNGSAEM|Eddie Bauer|Huckberry|IBK|Winia|위니아|세진컴퍼니|롯데|ロッテ|상미당|뮷즈|다이소몰|EPIK HIGH|LG사이언스|한국산업단지|National Inventors|Galchae|브랜드판다|Marshall|Tasty|Mas Studios', '공식'),
    (r'특허|Patents', '문서'),
    (r'Wikimedia|Free Footage', '자유이용'),
]
def cat_of(sc):
    pl = sc.get('source_platform'); st_ = sc.get('source_type')
    if st_ == 'comment_capture': return '댓글캡처'
    if st_ == 'motion_graphic': return '글자·그래픽'
    if st_ == 'official_still': return '공식사진'
    if pl == 'image': return '사진'
    ch = sc.get('source_channel') or ''
    for rx, c in CAT:
        if re.search(rx, ch): return c
    return '개인영상'
OUR_STILL = {'댓글캡처', '글자·그래픽', '공식사진', '사진', '문서'}
def our_md(sc):  # 키워드 자동 분류 [해석, 거칠다]
    t = ' '.join(str(sc.get(k) or '') for k in ('visual_query', 'selection_note'))
    if sc.get('source_type') == 'motion_graphic': return 'T'
    if sc.get('source_type') == 'comment_capture': return 'D'
    if re.search(r'상징|비유|symbol|metaphor', t, re.I): return 'Y'
    if re.search(r'분위기|대신|re-?enact|재연|mood|atmosphere|generic|stock|인파|사람들|crowd|people', t, re.I): return 'M'
    return 'D'

ours = []
for f in sorted(glob.glob(os.path.join(R, 'output', '*', '*', '03_timeline.json'))):
    d = json.load(open(f, encoding='utf-8')); sc = d['timeline_scenes']
    w = json.load(open(os.path.join(os.path.dirname(f), '02_words.json'), encoding='utf-8'))['aligned_captions']
    dur = {c['index']: c['duration_sec'] for c in w}
    acct = f.split(os.sep)[-3]; name = f.split(os.sep)[-2]
    secs = Counter(); srcsec = Counter(); mds = Counter(); seq = []; shots = []; prev = None
    for s in sc:
        t = dur.get(s['slot_index'], 0.0)
        u, a, b = s.get('source_url'), s.get('source_start_sec'), s.get('source_end_sec')
        cont = prev is not None and u == prev[0] and a is not None and prev[2] is not None and abs(a - prev[2]) < 0.3
        if cont: shots[-1] += t
        else: shots.append(t)
        prev = (u, a, b)
        c = cat_of(s); secs[c] += t; mds[our_md(s)] += t
        sid = s.get('source_url') or s.get('selected_scene_id'); srcsec[sid] += t; seq.append(sid)
    T = sum(secs.values())
    ours.append(dict(acct=acct, name=name, T=T, slots=len(sc), secs=secs, nsrc=len(srcsec), srcsec=srcsec,
                     sw=len(runs(seq)) - 1, still=sum(secs[k] for k in OUR_STILL) / T if T else 0,
                     md=mds, ff=cat_of(sc[0]), shot=st.median(shots), nshot=len(shots), runmed=st.median(runs(seq)), slotmed=st.median([dur.get(s['slot_index'], 0) for s in sc])))

p('# 우리 영상 (output/*/*/03_timeline.json, 슬롯 길이 = 02_words aligned_captions duration [측정])')
p(f'영상 {len(ours)}개 (A/B 재게시·같은 소재 재제작 포함)')
def oblock(title, os_):
    T = sum(x['T'] for x in os_); secs = Counter(); mds = Counter()
    for x in os_: secs.update(x['secs']); mds.update(x['md'])
    p(f'## {title} (영상 {len(os_)}, 총 {round(T)}초)')
    p('  길이 중앙', med([x['T'] for x in os_]), '초 | 슬롯 수 중앙', med([x['slots'] for x in os_]), '| 슬롯 길이 중앙', round(st.median([x['slotmed'] for x in os_]), 2), '초')
    p('  원본 영상 수 중앙', med([x['nsrc'] for x in os_]), '| 원본당 초 중앙', med([x['T'] / x['nsrc'] for x in os_]),
      '| 원본 바뀜(10초당) 중앙', med([10 * x['sw'] / x['T'] for x in os_]), '| 같은 원본 연속 슬롯 중앙', med([x['runmed'] for x in os_]))
    p('  화면이 이어지는 한 장면(같은 원본·이어지는 시각) 길이 중앙', round(st.median([x['shot'] for x in os_]), 2), '초 | 10초당 장면 바뀜 중앙', med([10 * (x['nshot'] - 1) / x['T'] for x in os_]))
    p('  가장 많이 쓴 원본 비율 중앙', pct(medr([max(x['srcsec'].values()) / x['T'] for x in os_]), 1))
    p('  소스 종류(초 비율):', ', '.join(f'{k} {pct(c, T)}' for k, c in secs.most_common()))
    p('  정지 화면(캡처·사진·문서·그래픽) 비율', pct(sum(secs[k] for k in OUR_STILL), T))
    p('  말-화면 일치(키워드 자동, 거침):', ', '.join(f'{k} {pct(c, T)}' for k, c in mds.most_common()))
    p('  0초 화면 종류:', dict(Counter(x['ff'] for x in os_)))
    p()
oblock('우리 전체', ours)
for a in sorted(set(x['acct'] for x in ours)):
    oblock(a, [x for x in ours if x['acct'] == a])
p('# 우리 영상별 (계정/이름 | 초 | 원본 수 | 바뀜 | 상위 종류 | 정지 비율 | 0초)')
for x in ours:
    top = '/'.join(f'{k}{round(c)}' for k, c in x['secs'].most_common(3))
    p(f'  {x["acct"]}/{x["name"][:28]} | {round(x["T"])} | {x["nsrc"]} | {x["sw"]} | {top} | {pct(x["still"], 1)} | {x["ff"]}')

with open(os.path.join(D, 'stats.txt'), 'w', encoding='utf-8') as fh:
    fh.write('\n'.join(out) + '\n')
print('wrote stats.txt', len(out), 'lines')
