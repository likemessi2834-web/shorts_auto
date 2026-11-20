"""T-072 말투 집계: 레퍼런스 정리본(clean_all.md + raw/*.json 시각) vs 우리 대본(output/*/*/01_script.json).
사용: python -I tone_stats.py <repo_root>   (결과: 표준 출력 + tone/stats.json)
"""
import json, re, sys, pathlib, statistics as st
from collections import Counter, defaultdict

ROOT = pathlib.Path(sys.argv[1])
TONE = ROOT / 'temp/T-072/tone'

def norm(s):
    s = re.sub(r'\[불명\]', '', s)
    s = re.sub(r'\[([^\]]*)\]', r'\1', s)
    return re.sub(r'\s+', ' ', s).strip()

def nchars(s):  # 공백 포함, 문장부호 제외 (R-22와 같은 단위)
    return len(re.sub(r'[.,?!·…"\'“”‘’()\-~:;/]', '', norm(s)))

def ending(s):
    t = norm(s).rstrip(' .!?…,')
    if not t:
        return 'empty'
    if re.search(r'(니다|니까)$', t): return '합쇼체(~습니다)'
    if re.search(r'(요|죠)$', t): return '해요체(~요/~죠)'
    if re.search(r'(다고|라고|대요|래)$', t): return '전언 꼬리(~다고)'
    if re.search(r'(다고|라고) 함$', t): return '전언+함(~다고 함)'
    if re.search(r'(다는데|라는데|다던데|라 하는데|다 하는데)$', t): return '전언 연결(~다는데)'
    if re.search(r'(는데|인데|은데|ㄴ데|한데|던데|길래|더니|면서|는데도)$', t): return '연결어미로 끊김(~는데)'
    if re.search(r'거임$', t): return '반말 명사형(~거임)'
    if re.search(r'(음|함|임|됨|옴|감|봄|줌|냄|씀|뜸|짐|춤|킴|림|침|름|님|짐|빔|굼|숨|품|럼|닮|앎|챔)$', t) and not re.search(r'(사람|마음|처음|다음|요즘|이름|여름|그림|느낌|바람|조금|지금|얼음|소금|무릎|아침|기름|게임|시스템|크림|프로그램|1황인 이유)$', t):
        return '반말 명사형(~음/~함/~임)'
    if re.search(r'(는 거|은 거|던 거|라는 거|다는 거|인 거|한 거|거|셈|듯)$', t): return '명사 꼬리(~거/~셈/~듯)'
    if re.search(r'(다|냐|느냐|어|아|야|지|네|자|게|까|래|걸|군|나)$', t): return '반말 해체·한다체(~다/~어/~지/~네)'
    return '명사·명사구로 끝(제목형)'

LINK = re.compile(r'(는데|인데|은데|한데|던데|길래|더니|니까|면서|다 보니|해서|아서|어서|라서|고 나서)')
MIMETIC = re.compile(r'(싹|쓱|딱|쏙|확|쭉|꾹꾹|살살|쫙|뚝딱|냅다|돌돌|조물조물|스멀스멀|꼭꼭|툭툭|쏠|흠뻑|바싹|듬뿍|펑|쾅|후다닥)')
INTENS = re.compile(r'(진짜|정말|완전|너무|엄청|무조건|아주|굉장히|훨씬|제일|가장|미친|장난 아니|대박|레전드|끝판왕|반칙|역대급|싹 다)')
ADDRESS = re.compile(r'(여러분|잘 들어|해 봐|보세요|보셈|하세요|사 오세요|챙기세요|주세요|있죠|않아\?|사람\?|앎\?|믿겠음\?|거 같지\?|해 주자|기억하자|저장)')
EXCL = re.compile(r'(^|\s)(와|우와|오|어|아|오마이갓|헐|대박)([,.!\s]|$)')
CONJ = re.compile(r'(^|\s)(근데|그런데|하지만|그래서|그러면|그럼|알고 보니|사실|심지어|게다가|결국|그리고|특히|무엇보다|다만|아무튼|그래도|순간|그러다)(\s|,|$)')

def sent_stats(sents):
    c = Counter(ending(s) for s in sents)
    lens = [nchars(s) for s in sents if nchars(s) > 0]
    text = ' '.join(norm(s) for s in sents)
    n = sum(lens) or 1
    return {
        'n_sent': len(lens), 'chars': n,
        'len_median': st.median(lens) if lens else 0,
        'len_p90': sorted(lens)[int(len(lens) * 0.9) - 1] if lens else 0,
        'share_ge50': round(sum(1 for x in lens if x >= 50) / len(lens), 2) if lens else 0,
        'endings': dict(c),
        'link_per100': round(len(LINK.findall(text)) * 100 / n, 2),
        'mimetic_per100': round(len(MIMETIC.findall(text)) * 100 / n, 2),
        'intens_per100': round(len(INTENS.findall(text)) * 100 / n, 2),
        'address': len(ADDRESS.findall(text)),
        'excl': len(EXCL.findall(text)),
        'conj': Counter(m[1] for m in CONJ.findall(text)),
        'first': norm(sents[0]) if sents else '', 'last': norm(sents[-1]) if sents else '',
    }

# ---- 레퍼런스
refs = []
cur = None
for line in (TONE / 'clean_all.md').read_text(encoding='utf-8').split('\n'):
    m = re.match(r'## (\S+) \| (.+?) \| (SHOP|GENERAL) \| (.+)$', line)
    if m:
        cur = {'id': m[1], 'ch': m[2], 'type': m[3], 'kind': m[4], 'N': [], 'P': []}
        refs.append(cur); continue
    m = re.match(r'([NDP]) (.+)$', line)
    if m and cur:
        cur['P' if m[1] == 'P' else 'N'].append(m[2])
ratio = {l.split('\t')[0]: float(l.split('\t')[2]) for l in (ROOT / 'temp/T-072/tone_ids.txt').read_text(encoding='utf-8').strip().split('\n')}
for r in refs:
    raw = json.loads((TONE / 'raw' / f"{r['id']}.json").read_text(encoding='utf-8'))['lines']
    txt = ' '.join(re.sub(r'(\[음악\]|\[[^\]]*\]|>>)', '', x['text']) for x in raw)
    dur = raw[-1]['end'] - raw[0]['start']
    r['cps_all'] = round(len(re.sub(r'[.,?!]', '', re.sub(r'\s+', ' ', txt).strip())) / dur, 2)
    r['dur'] = round(dur, 1)
    r['ratio'] = ratio[r['id']]
    r['stats'] = sent_stats(r['N'])
    r['narr_share'] = round(sum(nchars(s) for s in r['N']) / max(1, sum(nchars(s) for s in r['N'] + r['P'])), 2)

# ---- 우리 대본
ours = []
for p in sorted(ROOT.glob('output/*/*/01_script.json')):
    d = json.loads(p.read_text(encoding='utf-8'))
    t = d.get('clean_tts_text', '')
    sents = [s for s in re.split(r'(?<=[.?!])\s+', t.strip()) if s.strip()]
    w = p.parent / '02_words.json'
    dur = json.loads(w.read_text())['total_duration_sec'] if w.exists() else None
    o = {'id': p.parent.name, 'ch': p.parent.parent.name, 'stats': sent_stats(sents)}
    o['cps'] = round(nchars(t) / dur, 2) if dur else None
    ours.append(o)

def agg(items, key='stats'):
    E = Counter(); n = 0; L = []; link = []; mim = []; inten = []; addr = 0; excl = 0; conj = Counter(); ge50 = []
    for it in items:
        s = it[key]
        if not s['n_sent']: continue
        E.update(s['endings']); n += s['n_sent']; L.append(s['len_median']); ge50.append(s['share_ge50'])
        link.append(s['link_per100']); mim.append(s['mimetic_per100']); inten.append(s['intens_per100'])
        addr += s['address'] > 0; excl += s['excl'] > 0; conj.update(s['conj'])
    return {'videos': len(L), 'sent': n,
            'endings_pct': {k: round(v * 100 / n) for k, v in E.most_common()},
            'len_median_of_medians': st.median(L) if L else 0, 'share_ge50_median': st.median(ge50) if ge50 else 0,
            'link_per100_median': st.median(link) if link else 0, 'mimetic_per100_median': st.median(mim) if mim else 0,
            'intens_per100_median': st.median(inten) if inten else 0,
            'videos_with_address': addr, 'videos_with_excl': excl, 'conj_top': conj.most_common(12)}

narr = [r for r in refs if r['narr_share'] >= 0.6]
groups = {
    'REF 내레이션 위주(>=60%)': narr,
    'REF 반말 계열(방구석·선물가게·짤한줌·서로디·원정상)': [r for r in narr if r['ch'] in ('방구석 친구들', '선물가게', '짤한줌', '서로디 lody', '원정상')],
    'REF 존댓말 계열(누네띠네·쓸모있어·코코꿀템·봄집사·살림토끼·까리·발명킹)': [r for r in narr if r['ch'] in ('누네띠네', '쓸모있어', '코코꿀템', '봄집사', '살림토끼', '까리레시피', '발명킹밥테일')],
    'REF SHOP 내레이션': [r for r in narr if r['type'] == 'SHOP'],
    'REF GENERAL 내레이션': [r for r in narr if r['type'] == 'GENERAL'],
    'OURS 전체': ours,
}
for ch in ('ch1_story', 'ch2_pro', 'ch3_fomo', 'ch4_mix'):
    groups[f'OURS {ch}'] = [o for o in ours if o['ch'] == ch]

out = {'groups': {k: agg(v) for k, v in groups.items()}}
out['ref_cps'] = {'narr_median': st.median([r['cps_all'] for r in narr]), 'all_median': st.median([r['cps_all'] for r in refs]),
                  'by_video': {r['id']: (r['ch'], r['cps_all'], r['narr_share']) for r in refs}}
out['ours_cps'] = {'median': st.median([o['cps'] for o in ours if o['cps']]), 'by_video': {o['id']: o['cps'] for o in ours}}
out['ref_first_last'] = {r['id']: (r['ch'], r['type'], ending(r['N'][0]) if r['N'] else '', r['stats']['first'], ending(r['N'][-1]) if r['N'] else '', r['stats']['last']) for r in refs}
out['ours_first_last'] = {o['id']: (o['ch'], ending(o['stats']['first']), o['stats']['first'], ending(o['stats']['last']), o['stats']['last']) for o in ours}
out['ref_video'] = {r['id']: {'ch': r['ch'], 'type': r['type'], 'kind': r['kind'], 'ratio': r['ratio'], 'narr_share': r['narr_share'], 'cps_all': r['cps_all'], 'dur': r['dur'], 'len_median': r['stats']['len_median'], 'endings': r['stats']['endings'], 'link_per100': r['stats']['link_per100']} for r in refs}
out['ours_video'] = {o['id']: {'ch': o['ch'], 'len_median': o['stats']['len_median'], 'endings': o['stats']['endings'], 'link_per100': o['stats']['link_per100'], 'cps': o['cps']} for o in ours}
tmp = TONE / 'stats.json.tmp'
tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
tmp.replace(TONE / 'stats.json')
for k, v in out['groups'].items():
    print('\n###', k); print(json.dumps(v, ensure_ascii=False))
print('\nREF cps', out['ref_cps']['narr_median'], out['ref_cps']['all_median'], '| OURS cps', out['ours_cps']['median'])
