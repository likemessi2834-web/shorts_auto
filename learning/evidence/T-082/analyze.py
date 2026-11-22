# T-082 레퍼런스 공식집 집계. 입력(읽기 전용): temp/T-082/refs.json(extract.py), tags.tsv(손 태깅),
# temp/T-079/story/skel_data.py·index.json, temp/T-082/our.json(our.py). 출력: temp/T-082/counts.txt (원자적 쓰기).
# 멱등: 같은 입력 → 같은 출력(정렬 고정). 정규식 집계는 자막 오류·띄어쓰기 때문에 적게 센 값이다.
import json, os, re, sys
from collections import Counter, defaultdict
from statistics import median
R = '/home/user/shorts_auto'
sys.path.insert(0, f'{R}/temp/T-079/story')
from skel_data import V  # noqa
SK = {v['id']: v for v in V}
refs = {o['id']: o for o in json.load(open(f'{R}/temp/T-082/refs.json', encoding='utf-8'))}
our = json.load(open(f'{R}/temp/T-082/our.json', encoding='utf-8'))
CH = {k: o['ch'] for k, o in refs.items()}
SHORT = {'선물가게': '선물', '방구석 친구들': '방구석', '따봉햄찌': '따봉', '원정상': '원정상', '셀러박스': '셀러', '01년생 코인러': '짤한줌',
         '다이어트 레시피 택배': '다이어트', '안나픽': '안나픽', '쓸모있어': '쓸모', '봄집사': '봄집사', '누네띠네': '누네', '서로디 lody': '서로디',
         '까리레시피': '까리', '살림토끼': '살림토끼', '발명킹밥테일': '발명킹', '코코꿀템': '코코', '손민수식당': '손민수'}
def ch(i): return SHORT.get(CH[i], CH[i])
tags = {}
for line in open(f'{R}/temp/T-082/tags.tsv', encoding='utf-8'):
    if line.startswith('#') or not line.strip():
        continue
    p = line.rstrip('\n').split('\t')
    tags[p[0]] = dict(t=p[1].split(','), h=p[2], hs=p[3], hook=p[4], shape=p[5])
assert set(tags) == set(refs) == set(SK), (len(tags), len(refs), len(SK))
out = []
def w(s=''): out.append(s)
def summ(ids, k=3):
    ids = sorted(ids)
    chs = Counter(ch(i) for i in ids)
    return f"{len(ids)}개 / {len(chs)}채널 [{', '.join(f'{c}{n}' for c, n in chs.most_common())}] 예: {', '.join(ids[:k])}"
def fmtd(ids):
    return dict(Counter(SK[i]['fmt'] for i in ids).most_common())

# ---------- F1 제목 ----------
w('## F1 업로드 제목 태그 (여러 개 가능)')
bycode = defaultdict(list); bymain = defaultdict(list); first = defaultdict(list)
for i, t in tags.items():
    for j, c in enumerate(t['t']):
        bycode[c].append(i)
        m = re.match(r'\d+', c).group(0)
        if i not in bymain[m]:
            bymain[m].append(i)
        if j == 0:
            first[m].append(i)
for m in sorted(bymain, key=int):
    w(f"F1-{m}: 태그 {summ(bymain[m])} | 주 유형 {len(first[m])} | 포맷 {fmtd(bymain[m])} | SHOP {sum(refs[i]['cat']=='SHOP' for i in bymain[m])}")
    for c in sorted(k for k in bycode if re.match(rf'{m}[a-z]?$', k) and k != m):
        w(f"   {c}: {summ(bycode[c])}")
titles = {i: refs[i]['title'] for i in refs}
w()
w('### 제목 꼬리·형식 [측정]')
def has(p): return sorted(i for i, t in titles.items() if re.search(p, t))
for name, p in [('ㄷㄷ', 'ㄷㄷ'), ('ㅋㅋ', 'ㅋㅋ'), ('물음표', r'\?'), ('느낌표', r'!|‼'), ('말줄임 ..', r'\.\.'), ('해시태그', '#'), ('이모지', r'[\U0001F300-\U0001FAFF]'), ('따옴표 강조', "[‘’'']")]:
    ids = has(p)
    w(f"- {name}: {summ(ids)} | SHOP {sum(refs[i]['cat']=='SHOP' for i in ids)}")
def core(t):
    t = re.sub(r'#\S+', '', t)
    return re.sub(r'\s+', ' ', t).strip()
L = [len(core(t)) for t in titles.values()]
w(f"- 제목 길이(해시태그 뺌, 공백 포함) 중앙값 {median(L)} 범위 {min(L)}~{max(L)}")
for c in sorted(set(CH.values())):
    ids = [i for i in titles if CH[i] == c]
    w(f"   {SHORT.get(c,c)}: 길이 중앙값 {median(len(core(titles[i])) for i in ids)} n={len(ids)}")
PROPER = ['아웃백', '이삭', '비요뜨', '맥심', '이케아', '갤럭시', '아이폰', '삼성', '카카오', '컬러그램', '코스트코', '다이소', '쿠팡', '초코파이', '하이패스', '빌게이츠',
          '페이커', '아이유', '사나', '박정민', '브라이언', '이혜원', '안정환', '백지영', '이효리', '이영자', '전인화', '이민정', '김완선', '이시영', '강주은', 'BMW', 'GPT', '지피티', '성수동', '갤탭', '미국', '한국', '일본', '국가', '우리나라']
pn = {i: [p for p in PROPER if p in titles[i]] for i in titles}
w(f"- 고유명사(브랜드·인물·장소·나라) 든 제목: {summ([i for i in pn if pn[i]])}")
w(f"   그중 나라·국가 호명: {summ([i for i in pn if set(pn[i]) & {'미국','한국','일본','국가','우리나라'}])}")
w(f"   SHOP 선물가게 16개 중 고유명사: {sum(1 for i in pn if pn[i] and CH[i]=='선물가게')} — 파는 제품의 정식 이름은 0 [해석: 제목 확인]")

# ---------- F2 훅 ----------
w(); w('## F2 첫 문장 훅')
hb = defaultdict(list); hsb = defaultdict(list)
for i, t in tags.items():
    hb[t['h']].append(i); hsb[t['hs']].append(i)
def clen(s): return len(re.sub(r'[^\w\s]', '', s).strip())
for h in sorted(hb, key=lambda x: (x.startswith('X'), int(re.sub(r'\D', '', x) or 0))):
    ids = hb[h]
    lens = [clen(tags[i]['hook']) for i in ids]
    w(f"F2-{h}: {summ(ids)} | 포맷 {fmtd(ids)} | 길이 중앙값 {median(lens)}자 | 끝 {dict(Counter(tags[i]['shape'] for i in ids))}")
    for s in sorted(k for k in hsb if re.match(rf'{h}[a-z]$', k)):
        w(f"   {s}: {summ(hsb[s])}")
allL = [clen(t['hook']) for t in tags.values() if t['shape'] != 'V']
w(f"- 훅 길이(출연자 음성 빼고) 중앙값 {median(allL)}자, 22자 이하 {sum(l<=22 for l in allL)}/{len(allL)}")
w(f"- 끝 모양 전체 {dict(Counter(t['shape'] for t in tags.values()))}")
w(f"- 첫 문장 '~사람?' 호명 질문: {[i for i,t in tags.items() if t['hook'].endswith('사람')]}")
w('- 제목 주 유형 × 훅 주 유형(같은 영상)')
pair = Counter((re.match(r'\d+', t['t'][0]).group(0), t['h']) for t in tags.values())
w('   ' + ', '.join(f'F1-{a}×F2-{b}:{n}' for (a, b), n in pair.most_common(15)))

# ---------- F3 포맷별 시간 ----------
w(); w('## F3 포맷별 시각(초, 중앙값) [측정: T-079]')
fm = defaultdict(list)
for v in V:
    fm[v['fmt']].append(v)
idx = {r[0]: r for r in json.load(open(f'{R}/temp/T-079/story/index.json', encoding='utf-8'))}
for f, vs in sorted(fm.items(), key=lambda x: -len(x[1])):
    d = [idx[v['id']][5] for v in vs]
    def med(k):
        xs = [v[k] for v in vs if v[k] is not None]
        return median(xs) if xs else None
    w(f"{f} n={len(vs)} 길이 {median(d):.1f} turn {med('turn')} lc {med('lc')} peak {med('peak')} 계획단계>0 {sum(v['plan']>0 for v in vs)}")
# SHOP 썰만
sv = [v for v in V if v['fmt'] == '썰' and refs[v['id']]['cat'] == 'SHOP']
w(f"썰 SHOP n={len(sv)} 길이 {median(idx[v['id']][5] for v in sv):.1f} turn {median(v['turn'] for v in sv if v['turn'] is not None)} peak {median(v['peak'] for v in sv)}")
gv = [v for v in V if v['fmt'] == '썰' and refs[v['id']]['cat'] != 'SHOP']
w(f"썰 GEN n={len(gv)} 채널 {Counter(ch(v['id']) for v in gv)} 길이 {median(idx[v['id']][5] for v in gv):.1f} peak {median(v['peak'] for v in gv)}")

# ---------- F4 연결·전환 ----------
w(); w('## F4 연결·전환 문구 [측정: 자막 정규식, 적게 센 값]')
FAM = {
    '꺾기(하지만·근데·문제는·알고 보니)': r'하지만|근데|그런데|문제는|알고 ?보니|그러나|반면',
    '통념 깨기(단순히 ~ 아니라·~가 아니라)': r'단순히|뿐만이? 아니|때문이 아니|게 아니라|가 아니라',
    '지연(바로·비밀은·따로 있·포인트)': r'그건 바로|이건 바로|바로 [가-힣]+(?:입니다|임|이었|였)|비밀은|정체는|따로 있|포인트|진짜는',
    '재점화 질문(~까·~길래·뭘까)': r'[을를]까|일까|ㄹ까|길래|뭘까|었을까|을까요|과연',
    '의심 대변(싶은데·아니냐·반신반의·될까)': r'싶은데|싶었는데|싶지만|보이지만|아니냐|아니야\?|반신반의|되겠어|될까 싶|봅시다|거 아닌가',
    '덤 접속(심지어·무엇보다·하물며·게다가)': r'심지어|무엇보다|하물며|게다가|더 좋은 건|거기다|뿐만 아니라',
    '결과 접속(결국·그래서·그렇게)': r'결국|그래서|그렇게 해서|덕분에',
    '시간 점프(n년 뒤·그러다)': r'\d+ ?년 ?(?:뒤|후|만에)|몇 년 뒤|그러다|그로부터',
}
for name, p in FAM.items():
    hits = defaultdict(list)
    for i, o in refs.items():
        dur = idx[i][5] or 1
        for t, x in o['lines']:
            if re.search(p, x):
                hits[i].append(t / dur)
    pos = [r for i in hits for r in hits[i]]
    firstpos = [min(hits[i]) for i in hits]
    oc = sum(1 for o in our if re.search(p, o['tts']))
    oc_n = sum(len(re.findall(p, o['tts'])) for o in our)
    w(f"- {name}: {summ(hits)} | 횟수 {len(pos)} | 위치 중앙값 {median(pos)*100:.0f}% (첫 등장 {median(firstpos)*100:.0f}%) | 포맷 {fmtd(hits)} | 우리 {oc}/48 영상, {oc_n}회")
# 장치 태그(T-079) 별 우리 대본 비교는 story.md F 절 인용

# ---------- F5 증거 ----------
w(); w('## F5 증거·신뢰 [해석 태그 T-079] 사회적 증거 sp / 권위 au × 포맷')
for k in ['sp', 'au']:
    d = defaultdict(list)
    for v in V:
        for x in v[k]:
            d[x].append(v['id'])
    for x, ids in sorted(d.items(), key=lambda z: -len(z[1])):
        w(f"  {k}:{x}: {summ(ids)} | 포맷 {fmtd(ids)}")
# 화면 증거: 카드 wow 표 키워드
w('  화면 증거 키워드(도시에 카드 절, 영상 수)')
for name, p in [('시연', '시연'), ('나란히·비교', '나란히|비교'), ('전후', '전후|before|비포'), ('캡처(댓글·문자·DM·리뷰)', '캡처|DM|문자|리뷰 화면|댓글 캡처'), ('클로즈업·단면', '클로즈업|단면|확대'), ('기록·보도 화면(흑백·뉴스·판결)', '흑백|뉴스|보도|판결|기사')]:
    ids = []
    for i in refs:
        txt = open(f'{R}/temp/T-079/story/dossier/{i}.md', encoding='utf-8').read().split('## card', 1)[-1]
        if re.search(p, txt):
            ids.append(i)
    w(f"   {name}: {summ(ids)}")
w('  우리 대본(정규식): ' + ', '.join(f"{n} {sum(1 for o in our if re.search(p, o['tts']))}/48" for n, p in [
    ('연도·숫자', r'\d{4}년|\d+(?:만|억|천|백)? ?(?:개|명|원|잔|년|%|킬로)'), ('댓글·후기', '댓글|후기|써 본 사람|써본 사람'), ('전문가·경력', r'셰프|장인|명장|원장|교수|반장|약사|바리스타|\d+년 (?:동안|넘)'), ('품절·줄', '품절|동났|줄 서|대기'), ('특허·법원·기관', '특허|법원|판결|명예의 전당')]))

# ---------- F6 반전 ----------
w(); w('## F6 반전 종류 × 포맷 [해석 태그 T-079]')
d = defaultdict(list)
for v in V:
    for x in v['rev'] or ['없음']:
        d[x].append(v['id'])
for x, ids in sorted(d.items(), key=lambda z: -len(z[1])):
    w(f"- {x}: {summ(ids, 5)} | 포맷 {fmtd(ids)} | SHOP {sum(refs[i]['cat']=='SHOP' for i in ids)}")

# ---------- F7 마무리 × 포맷 (structures S-3 사례 id) ----------
w(); w('## F7 마무리 유형 × 포맷 (S-3 사례를 T-079 포맷에 붙임)')
S3 = {'①한줄평': 'eovc sms fIs 9uW JoB 8of 6L5 7mvk REGF ZBoc MUPk BXrt ZvjH RIJq ClEz yHo1 R1Ob',
      '②펀치라인': 'Tmr2 5lA 3Pj Kxcx waG sdOM jN yHnZ lanU',
      '③정보·이득': 'K16 0F Xi7 ILI nt6 aaio z96',
      '④CTA': '8dYQ TR5 uoWv 8Ed Q3E iROW',
      '⑤인물발언': 'W0q YxAf Vhcte Yu1 DjW',
      '⑥결심': 'SwZ imX m-n 0RN',
      '⑦질문': '7_so 3jzy pPM Dcc',
      '⑧권유': 'otI rLsT Hlu YYb',
      '⑨평판': 'yf v8E 8iE',
      '⑩정체공개': 'cq56 6bMV'}
pref = {i[:4]: i for i in refs}
for k, s in S3.items():
    ids = []
    for p in s.split():
        m = [i for i in refs if i.startswith(p)]
        ids += m[:1]
    w(f"- {k}: {len(ids)} | 포맷 {fmtd(ids)}")
w(f"- 우리 4단계 이름 유형 분포: {Counter(re.findall(r'[①②③④⑤⑥⑦⑧⑨⑩⑪]', ' '.join(o['s4'] for o in our))).most_common()} (이름에 번호 없는 것 {sum(1 for o in our if not re.search(r'[①-⑪]', o['s4']))})")

# ---------- F8 말 걸기·반응 ----------
w(); w('## F8 말 걸기·반응 [측정: 정규식 + T-079 태그]')
F8 = {
    '2인칭 지시·권유(~해 봐·~하세요·~하실)': r'해 ?봐|해보세요|해 보세요|하세요|하실 ?때|하시는|드셔|어떠세요|하셈',
    '여러분 호칭': r'여러분',
    '감탄(와·우와·오·대박·미쳤)': r'(?:^|\s)(?:와|우와|오|헐)(?:\s|,|$)|대박|미쳤',
    '동의 구하기(~죠·~잖아·~지 않아)': r'죠[\.\?]?$|잖아|지 않아|않나요',
    '수사 질문(~일까요·~했을까요)': r'까요|을까\?|ㄹ까\?',
}
for name, p in F8.items():
    ids = [i for i, o in refs.items() if any(re.search(p, x) for t, x in o['lines'])]
    oc = sum(1 for o in our if re.search(p, o['tts']))
    w(f"- {name}: {summ(ids)} | 포맷 {fmtd(ids)} | 우리 {oc}/48")
for k in ['RQ', 'QZ', 'DV', 'HC', 'RF', 'AD', 'DL', 'ES', 'NP', 'PF', 'SN', 'LV']:
    ids = [v['id'] for v in V if k in v['dev']]
    w(f"  장치 {k}: {summ(ids)} | 포맷 {fmtd(ids)}")
w(f"- CTA 종류 {dict(Counter(v['cta'] for v in V))}")
w(f"- 우리 첫 문장 '~사람?': {sum(1 for o in our if re.search(r'사람\?', o['first']))}/48, 물음표로 끝: {sum(1 for o in our if o['first'].endswith('?') or '?' in o['first'][:30])}/48")

# ---------- F9 패키징 ----------
w(); w('## F9 설명란·고정댓글 [공개 DB, 판정은 정규식 + 해석]')
def d1(o): return o['desc'].splitlines()[0].strip() if o['desc'] else ''
DESC = [('빈 칸', lambda s: s == ''), ('해시태그만', lambda s: s.startswith('#')), ('수수료 고지', lambda s: '수수료' in s), ('출처 표기', lambda s: bool(re.search('출처|토대로|참고|채널 가시면|발견해주신', s))), ('요약·약속 문장', lambda s: True)]
seen = set()
for name, f in DESC:
    ids = [i for i, o in refs.items() if i not in seen and f(d1(o))]
    seen |= set(ids)
    w(f"- 설명란 첫 줄 {name}: {summ(ids)}")
w(f"- 설명란 어딘가 해시태그: {summ([i for i,o in refs.items() if '#' in o['desc']])}")
w(f"- 제목 해시태그 수 중앙값(있는 영상): {median([len(re.findall('#', refs[i]['title'])) for i in refs if '#' in refs[i]['title']])}")
OWN = r'링크|클릭|구매|수수료|내용 ?요약|❇️|☑️|📌|스티커|확인가능|확인 가능|토대로'
own = {i: o['pinned'].split('---')[0].strip() for i, o in refs.items() if re.search(OWN, o['pinned'].split('---')[0])}
w(f"- 채널이 쓴 고정댓글로 보이는 것(첫 덩어리에 구매·링크·요약 표지): {summ(own)}")
PIN = [('구매 안내(링크·클릭·스티커)', r'링크|클릭|스티커|구매'), ('수수료 고지', '수수료'), ('내용 요약(번호 목록)', r'요약|1\.'), ('면책·출처', '토대로|일방적|출처'),
       ('영상 밖 TMI(사실·수치·비하인드)', r'mg|함량|생산|고집|지도|사실|라고 하네|한다고|있었|이유'), ('활용 팁', r'좋대|섞어|먹으면|쓰면|하면 ?됨|하면 돼'), ('대체·품절·가격 정정', r'품절|대체|변경|동일제품은 아니|2만원대|서비스종료|종료'),
       ('구독·다음 편 예고', r'구독|다음 레시피|관련동영상|시리즈'), ('제보 요청', r'공유해주시면|알려주시면|궁금하거나')]
for name, p in PIN:
    ids = [i for i, s in own.items() if re.search(p, s)]
    w(f"   {name}: {summ(ids)}")

# ---------- 우리 제목 ----------
w(); w('## 우리 제목 48개 [측정]')
w(f"- selected_formula: {Counter(re.match(r'[①②③④⑤]', o['formula']).group(0) if re.match(r'[①②③④⑤]', o['formula']) else o['formula'] for o in our).most_common()}")
for name, p in [('⑦에 이유', '이유'), ('⑦ 사람으로 끝', '사람$'), ('⑦ 숫자', r'\d'), ('⑦ 꼬리 ㄷㄷ/?/!/..', r'ㄷㄷ|\?|!|\.\.'), ('⑦ 고유명사(인물·브랜드)', '브라이언|미쓰라|장동건|한고은|청소광|스타벅스|크래미|다이소|호텔|셰프|챔피언|명장|반장|원장|담당자')]:
    w(f"- {name}: {sum(1 for o in our if re.search(p, o['up']))}/48")
w(f"- ⑦ 길이 중앙값 {median(len(o['up']) for o in our)}, ② 길이 중앙값 {median(len(o['banner'].replace(chr(10),' ')) for o in our)}, ②=⑦ 같은 문장 {sum(1 for o in our if o['banner'].replace(chr(10),' ').strip()==o['up'].strip())}/48")
w(f"- ② 끝말: {Counter(re.findall(r'(이유|사람|것|정체|비밀|비율|법)$', ' '.join(o['banner'].replace(chr(10),' ').strip()+chr(10) for o in our), re.M)).most_common()}")

# ---------- 우리 48개 손 태깅(our_tags.tsv) ----------
ot = [l.rstrip('\n').split('\t') for l in open(f'{R}/temp/T-082/our_tags.tsv', encoding='utf-8') if l.strip() and not l.startswith('#')]
assert len(ot) == len(our) == 48
w(f"- 우리 ⑦ F1 주 유형: {sorted(Counter(re.match(r'\d+', t[1]).group(0) for t in ot).items(), key=lambda x: int(x[0]))}")
w(f"- 우리 첫 문장 F2 주 유형: {sorted(Counter(t[2] for t in ot).items(), key=lambda x: int(x[0]))}")
w(f"- 레퍼런스 ⑦ F1 주 유형: {sorted(Counter(re.match(r'\d+', t['t'][0]).group(0) for t in tags.values()).items(), key=lambda x: int(x[0]))}")

tmp = f'{R}/temp/T-082/counts.txt.tmp'
open(tmp, 'w', encoding='utf-8').write('\n'.join(out) + '\n')
os.replace(tmp, f'{R}/temp/T-082/counts.txt')
print('\n'.join(out))
