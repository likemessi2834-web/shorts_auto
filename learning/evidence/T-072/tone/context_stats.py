"""T-072 후속: 레퍼런스 말투를 '맥락(포맷)'별로 나눠 영상 단위 평균을 구하고, 우리 대본과 비교한다.
사용: python3 -I temp/T-072/tone/context_stats.py <repo_root>
입력: temp/T-072/tone/clean_all.md (N/D/P 줄), output/*/*/01_script.json (caption_chunks의 문장 묶음)
출력: 표준 출력(표) + temp/T-072/tone/context_stats.json (원자적 쓰기, 같은 입력이면 같은 결과)

정의
- 대상 문장: 레퍼런스 = N(내레이션) + D(내레이션 목소리가 연기하는 인물 대사) 줄. P(출연자 본인 발화)는 뺀다.
  우리 = caption_chunks의 sentence_group_id 한 묶음 = 한 문장(full_sentence_tts).
- 끝맺음 8종(+기타): ㅁ끝(~음/~함/~임/~됨/~거임/~다고 함) / ~는 거·~셈·~듯 / 명사구 / 한다체·해체 / 해요체 / 합쇼체 /
  ~다고.(함 없는 전언 꼬리) / 직접 인용(D 줄 = 인물 말을 그대로 연기) / 기타(~는데 등 연결어미로 끊김).
  D 줄은 1차 분류에서 '직접 인용'으로 센다. 대사 속 꼬리 모양도 따로 센다(form_*: D 줄도 꼬리 모양으로 분류).
- 글자 수: 공백 포함, 문장부호·대괄호 제외(R-22와 같은 단위).
- 연결문: 문장 안(끝이 아닌 자리)에 사실을 잇는 연결어미가 1개 이상 있는 문장.
  연결어미 = ~는데/인데/은데/한데/던데, ~길래, ~더니, ~니까, ~면서, ~다며/라며/다면서/라면서, ~다 보니, ~자마자,
  ~해서/아서/어서/여서/라서/(돼·져·와·워·줘·봐·셔·쳐·켜·려)서, ~고 나서, ~는 바람에. (~고, ~면 조건은 세지 않는다.)
- 청크 수: src/scriptwriter.py split_into_short_syntactic_chunks와 같은 규칙을 14자 상한(CLAUDE.md ④)으로 돌린 값.
  우리 대본은 실제 caption_chunks 수도 함께 적는다.
- 집계: 영상마다 값을 구한 뒤 맥락 안에서 영상 단위 평균(표준편차)·중앙값. 문장 수 많은 영상이 쏠리지 않게 한다.
"""
import json, re, sys, pathlib, statistics as st
from collections import Counter, OrderedDict

ROOT = pathlib.Path(sys.argv[1]).resolve()
TONE = ROOT / 'temp/T-072/tone'

# ---------------- 맥락 분류 (근거: structures.md S-3 '맥락별 맞는 유형', S-14 목록형, taxonomy L5 구조 포맷)
CTX_NAMES = OrderedDict([
    ('A1', '썰·비하인드·이슈 — 전언 요약형'),
    ('A2', '썰·이슈 — 대사·대화 재연형'),
    ('B', '실용 팁·사용법'),
    ('C', '추천·목록(N가지)'),
    ('D', '연예인·인물 발언형'),
    ('E', '레시피'),
    ('F', '1인칭 경험담(추천·후기)'),
])
# 레퍼런스 내레이션 위주 29개. 값 = (맥락, 화자 방식)
REF_CTX = {
    'ILIiqCJAOSI': ('A1', '전언 요약'), '8iEhEniPpjE': ('A1', '전언 요약'), 'yf_OrRKPkLI': ('A1', '전언 요약'),
    '5lAWl5xw9o8': ('A1', '전언 요약'), 'yHnZ8-P1_XY': ('A2', '대사 재연'), 'cq56xHGwarA': ('A2', '대사 재연'),
    'Tmr2rfcUH54': ('A2', '대사 재연'),
    'uoWvLVpfhEg': ('B', '설명'), 'cuFx_0gAQ-U': ('B', '대사 재연'), 'DccCiUHghTw': ('B', '1인칭 혼잣말'),
    'FrQqZ81KR7E': ('B', '1인칭 제작기'), 'lanUhKKBCmI': ('B', '1인칭 제작기'),
    'lCMI9csboo0': ('C', '설명'), 'dt34AMnw4Tg': ('C', '설명'), 'jt8ZneBs6-4': ('C', '설명'), 'mZTlZdDCoIg': ('C', '설명'),
    'aaio0VAIIU4': ('C', '설명'), 'z96hbxzM6UQ': ('C', '설명'), 'LohogYg1dJI': ('C', '설명'), '8Ed-7lqdznc': ('C', '설명'),
    '8dYQP002YHo': ('C', '대사 재연'), 'TR5XMJORBAI': ('C', '대사 재연'),
    'DjWwcMST5fo': ('E', '1인칭 설명'),
    'Q3EWZdaDGpE': ('F', '1인칭 경험'), 'iROWqeoRkiI': ('F', '1인칭 경험'), 'E-UK1jMSsBs': ('F', '1인칭 경험'),
    '5yHXwjNbaeA': ('F', '1인칭 경험'), 'R1Ob3PHrPnk': ('F', '1인칭 경험'), '0RNLKf4QEqw': ('F', '1인칭 혼잣말'),
}
# 출연자 본인 발화 위주 11개(따로 둔다). 내레이션 줄만 참고로 잰다.
PERF_CTX = {
    '7mvkxy428Ak': 'D', 'YxAfcBsUDXk': 'D', 'W0qBPDuwnKI': 'D', 'nt6WIGFmILE': 'D', 'rtfkQr2fs_0': 'D',
    'Vhcte4OLmBg': 'D', 'otI4dGlA3iI': 'D', 'o3ggfYk73wc': 'D',
    'Yu1YYz57WXI': 'E', 'HluEhh1YCZ4': 'E', 'rLsT-E-tD8Y': 'E',
}
# 우리 대본 32개: 폴더 이름의 고유ID(날짜_번호) + 계정 → 맥락
OURS_CTX = {
    ('ch2_pro', '20261112_001'): 'B', ('ch2_pro', '20261112_002'): 'B', ('ch2_pro', '20261112_003'): 'B',
    ('ch2_pro', '20261112_004'): 'E', ('ch2_pro', '20261113_001'): 'D', ('ch2_pro', '20261113_002'): 'B',
    ('ch2_pro', '20261113_003'): 'B', ('ch2_pro', '20261113_004'): 'B', ('ch2_pro', '20261113_005'): 'B',
    ('ch3_fomo', '20261113_003'): 'D',
    ('ch4_mix', '20261113_008'): 'B', ('ch4_mix', '20261114_010'): 'B',
}  # 나머지(ch1 전부, ch3 나머지, ch4 뮷즈·밴드에이드)는 A1

NOUN_M = {'사람', '마음', '처음', '다음', '요즘', '이름', '여름', '느낌', '바람', '조금', '지금', '얼음', '소금',
          '아침', '기름', '게임', '시스템', '크림', '프로그램', '컴', '팀', '샴푸', '밤', '몸', '맘', '힘', '꿈', '잠',
          '점', '섬', '짐', '김', '춤', '삼', '참', '틈', '땀', '셈'}


def norm(s):
    s = re.sub(r'\[불명\]', '', s)
    s = re.sub(r'\[([^\]]*)\]', r'\1', s)
    return re.sub(r'\s+', ' ', s).strip()


def bare(s):  # 문장부호 제외(공백 유지)
    return re.sub(r'\s+', ' ', re.sub(r'[.,?!·…"\'“”‘’()\-~:;/]', '', norm(s))).strip()


def nchars(s):
    return len(bare(s))


def jong(ch):
    o = ord(ch) - 0xAC00
    return o % 28 if 0 <= o < 11172 else -1


def form(s):
    """문장 꼬리 모양(1차 분류에서 D 줄은 '직접 인용'으로 덮어쓴다)."""
    t = norm(s).rstrip(' .!?…,')
    if not t:
        return None
    last = t.split()[-1]
    if t.endswith('니다') or (t.endswith('니까') and len(t) > 2 and (t[-3] == '습' or jong(t[-3]) == 17)): return '합쇼체'
    if re.search(r'(요|죠)$', t): return '해요체'
    if re.search(r'(다고|라고) 함$', t): return 'ㅁ끝'  # ~다고 함 (따로도 센다)
    if re.search(r'(더라고|거든)$', t): return '한다체·해체'  # 회상·해체 종결("나오더라고", "싶었거든")
    if re.search(r'(다고|라고|대|래)$', t): return '~다고.'
    if re.search(r'(데|길래|더니|면서|지만|니까|다가|면|[아어해라져돼와워줘봐려]서|고)$', t) or \
            (len(last) >= 3 and re.search(r'(가|를|을|한테|에게)$', last)):
        return '기타(연결어미 끊김)'
    if re.search(r'(야|냐|지|네|어) (이거|이건|이게)$', t): return '한다체·해체'  # 도치("나 뭐야 이거")
    if last in ('가지', '소다', '하나', '열하나'): return '명사구'
    if jong(last[-1]) in (16, 10) and last not in NOUN_M and not re.search(r'(사람|마음|처음|다음|요즘|이름|여름|느낌|바람|얼음|소금|아침|기름|게임|크림)$', last):
        return 'ㅁ끝'
    if re.search(r'(는 거|은 거|던 거|라는 거|다는 거|인 거|한 거|운 거|된 거|런 거|거|셈|듯)$', t): return '~는 거·셈·듯'
    if re.search(r'(다|냐|느냐|어|아|야|지|네|자|게|까|래|걸|군|나|줘|봐|와|워|해|돼|져|셈)$', t) and not re.search(r'(하나|여기|바로 [^ ]+)$', t):
        return '한다체·해체'
    return '명사구'


LINK = re.compile(r'(는데|인데|은데|한데|던데|길래|더니|니까|면서|다며|라며|다면서|라면서|다 보니|자마자|고 나서|는 바람에|'
                  r'해서|아서|어서|여서|라서|[돼져와워줘봐셔쳐켜려]서)(?=\s)')


def n_links(s):
    return len(LINK.findall(bare(s) + ' ')) - (1 if re.search(LINK.pattern.replace('(?=\\s)', '') + r'$', bare(s)) else 0)


# ---- src/scriptwriter.py 청크 규칙 복사(읽기 전용 재현, max_chars=14)
DET = {"몇", "몇천", "몇만", "수만", "수천", "수백", "단", "딱", "약", "총", "각", "매", "전", "한", "두", "세", "네", "이", "그", "저",
       "이런", "그런", "어떤", "무슨", "더", "안", "못"}
BOUND = {"원", "원대", "원대로", "만원", "만원대", "만원대로", "천원", "천원대", "명", "명의", "개", "개가", "번", "번에", "초", "초만에",
         "분", "시간", "배", "배나", "위", "황", "황인", "거", "건", "게", "걸", "것", "수", "줄", "리", "점", "중", "등", "분들", "사람들",
         "이유", "이유가", "정체", "때문", "덕분", "만의", "만에"}


def merge_bound(words):
    out, i = [], 0
    while i < len(words):
        cur = words[i]
        while i + 1 < len(words):
            nxt = re.sub(r"[^\w가-힣]", "", words[i + 1])
            cl = cur.split()[-1]
            if (cl in DET or nxt in BOUND or any(c.isdigit() for c in cl) and len(nxt) <= 3) and len(f"{cur} {words[i+1]}") <= 9:
                cur = f"{cur} {words[i+1]}"; i += 1
            else:
                break
        out.append(cur); i += 1
    return out


def n_chunks(s, mx=14):
    p = bare(s)
    if len(p) <= mx:
        return 1 if p else 0
    chunks, cur = [], ''
    for u in merge_bound(p.split()):
        cand = f'{cur} {u}'.strip() if cur else u
        if len(cand) <= mx:
            cur = cand
        else:
            if cur: chunks.append(cur)
            cur = u
    if cur:
        if chunks and len(cur) <= 4 and len(chunks[-1]) + 1 + len(cur) <= mx + 2:
            chunks[-1] += ' ' + cur
        else:
            chunks.append(cur)
    return len(chunks)


CATS = ['ㅁ끝', '~는 거·셈·듯', '명사구', '한다체·해체', '해요체', '합쇼체', '~다고.', '직접 인용', '기타(연결어미 끊김)']
BINS = [(0, 15), (16, 30), (31, 50), (51, 80), (81, 999)]


def video_metrics(sents):
    """sents: [(text, is_quote)]"""
    sents = [(t, q) for t, q in sents if nchars(t) > 0]
    n = len(sents)
    if not n:
        return None
    prim, frm = Counter(), Counter()
    rows = []
    for t, q in sents:
        f = form(t)
        frm[f] += 1
        c = '직접 인용' if q else f
        prim[c] += 1
        rows.append((c, f, nchars(t), n_links(t), n_chunks(t), norm(t)))
    lens = [r[2] for r in rows]
    links = [r[3] for r in rows]
    chs = [r[4] for r in rows]
    return {
        'n_sent': n, 'chars': sum(lens),
        'end_pct': {k: round(prim[k] * 100 / n, 1) for k in CATS},
        'form_m_pct': round(frm['ㅁ끝'] * 100 / n, 1),
        'form_pct': {k: round(frm[k] * 100 / n, 1) for k in CATS if k != '직접 인용'},
        'quote_pct': round(sum(1 for t, q in sents if q) * 100 / n, 1),
        'dago_ham': sum(1 for r in rows if re.search(r'(다고|라고) 함[.?!]?$', r[5])),
        'len_mean': round(st.mean(lens), 1), 'len_median': st.median(lens), 'len_max': max(lens),
        'bins_pct': [round(sum(1 for x in lens if a <= x <= b) * 100 / n, 1) for a, b in BINS],
        'link_sent_pct': round(sum(1 for x in links if x >= 1) * 100 / n, 1),
        'link_sent_n': sum(1 for x in links if x >= 1),
        'link2_sent_n': sum(1 for x in links if x >= 2),
        'chunks_max': max(chs), 'chunks_mean': round(st.mean(chs), 2),
        'chunks_ge5_n': sum(1 for x in chs if x >= 5),
        'rows': rows,
    }


def agg(vids):
    """영상 단위 평균(표준편차)·중앙값."""
    if not vids:
        return None
    def ms(vals):
        m = st.mean(vals)
        return {'mean': round(m, 1), 'sd': round(st.pstdev(vals), 1) if len(vals) > 1 else 0.0,
                'median': round(st.median(vals), 1), 'min': min(vals), 'max': max(vals)}
    out = {'videos': len(vids)}
    for k in CATS:
        out['end_' + k] = ms([v['end_pct'][k] for v in vids])
        if k != '직접 인용':
            out['form_' + k] = ms([v['form_pct'][k] for v in vids])
    for k in ('form_m_pct', 'dago_ham', 'len_mean', 'len_median', 'len_max', 'link_sent_pct', 'link_sent_n',
              'link2_sent_n', 'chunks_max', 'chunks_mean', 'chunks_ge5_n', 'n_sent', 'chars'):
        out[k] = ms([v[k] for v in vids])
    for i, (a, b) in enumerate(BINS):
        out[f'bin_{a}-{b}'] = ms([v['bins_pct'][i] for v in vids])
    return out


# ---------------- 레퍼런스 읽기
refs, cur = [], None
for line in (TONE / 'clean_all.md').read_text(encoding='utf-8').split('\n'):
    m = re.match(r'## (\S+) \| (.+?) \| (SHOP|GENERAL) \| (.+)$', line)
    if m:
        cur = {'id': m[1], 'ch': m[2], 'type': m[3], 'lines': []}
        refs.append(cur); continue
    m = re.match(r'([NDP]) (.+)$', line)
    if m and cur:
        cur['lines'].append((m[1], m[2]))
assert len(refs) == 40, len(refs)
assert set(REF_CTX) | set(PERF_CTX) == {r['id'] for r in refs}

ref_v = {}
for r in refs:
    sents = [(t, k == 'D') for k, t in r['lines'] if k in 'ND']
    v = video_metrics(sents)
    if v is None:
        continue
    v['ch'], v['type'] = r['ch'], r['type']
    if r['id'] in REF_CTX:
        v['ctx'], v['voice'], v['group'] = REF_CTX[r['id']][0], REF_CTX[r['id']][1], 'narr'
    else:
        v['ctx'], v['voice'], v['group'] = PERF_CTX[r['id']], '출연자 클립 위주', 'perf'
    ref_v[r['id']] = v

# ---------------- 우리 대본 읽기
ours_v = {}
for p in sorted(ROOT.glob('output/*/*/01_script.json')):
    d = json.loads(p.read_text(encoding='utf-8'))
    acc, folder = p.parent.parent.name, p.parent.name
    uid = '_'.join(folder.split('_')[:2])
    groups = OrderedDict()
    for c in d.get('caption_chunks', []):
        groups.setdefault(c['sentence_group_id'], []).append(c)
    sents = [(g[0]['full_sentence_tts'], bool(re.search(r'["“”]', g[0]['full_sentence_tts']))) for g in groups.values()]
    v = video_metrics(sents)
    v['actual_chunks'] = [len(g) for g in groups.values()]
    v['actual_chunks_max'] = max(v['actual_chunks'])
    v['ch'], v['ctx'] = acc, OURS_CTX.get((acc, uid), 'A1')
    ours_v[f'{acc}/{folder}'] = v

# ---------------- 집계
res = {'definition': __doc__, 'ctx_names': CTX_NAMES, 'ref_ctx': {}, 'ours_ctx': {}, 'ref_all': None}
narr = {k: v for k, v in ref_v.items() if v['group'] == 'narr'}
res['ref_all'] = agg(list(narr.values()))
res['ref_all_banmal'] = agg([v for v in narr.values() if v['end_pct']['해요체'] + v['end_pct']['합쇼체'] < 30])
for c in CTX_NAMES:
    vs = [v for v in narr.values() if v['ctx'] == c]
    res['ref_ctx'][c] = {'agg': agg(vs), 'ids': sorted(k for k, v in narr.items() if v['ctx'] == c),
                         'channels': sorted({v['ch'] for v in vs})}
    os_ = [v for v in ours_v.values() if v['ctx'] == c]
    res['ours_ctx'][c] = {'agg': agg(os_), 'ids': sorted(k for k, v in ours_v.items() if v['ctx'] == c),
                          'actual_chunks_max': max([v['actual_chunks_max'] for v in os_], default=0)}
perf = {k: v for k, v in ref_v.items() if v['group'] == 'perf'}
res['ref_perf'] = {c: {'agg': agg([v for v in perf.values() if v['ctx'] == c]),
                       'ids': sorted(k for k, v in perf.items() if v['ctx'] == c)} for c in ('D', 'E')}
res['ours_all'] = agg(list(ours_v.values()))
res['ref_video'] = {k: {kk: vv for kk, vv in v.items() if kk != 'rows'} for k, v in sorted(ref_v.items())}
res['ours_video'] = {k: {kk: vv for kk, vv in v.items() if kk != 'rows'} for k, v in sorted(ours_v.items())}
res['ref_rows'] = {k: v['rows'] for k, v in sorted(ref_v.items())}
res['ours_rows'] = {k: v['rows'] for k, v in sorted(ours_v.items())}

tmp = TONE / 'context_stats.json.tmp'
tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
tmp.replace(TONE / 'context_stats.json')


# ---------------- 출력
def line(name, a, extra=''):
    if not a:
        print(f'| {name} | - |'); return
    e = a
    print(f"| {name} | {a['videos']} | " + ' / '.join(f"{e['end_'+k]['mean']:.0f}" for k in CATS) +
          f" | {e['form_m_pct']['mean']:.0f} | {e['len_mean']['mean']:.0f} / {e['len_median']['mean']:.0f} (±{e['len_mean']['sd']:.0f})"
          f" | " + ' / '.join(f"{e[f'bin_{x}-{y}']['mean']:.0f}" for x, y in BINS) +
          f" | {e['link_sent_pct']['mean']:.0f} (±{e['link_sent_pct']['sd']:.0f}) · {e['link_sent_n']['mean']:.1f}개"
          f" | {e['len_max']['mean']:.0f} (±{e['len_max']['sd']:.0f}) · 최대 {e['len_max']['max']}"
          f" | {e['chunks_max']['mean']:.1f} (±{e['chunks_max']['sd']:.1f}) · 최대 {e['chunks_max']['max']}"
          f" | {e['n_sent']['mean']:.1f} | {e['chars']['mean']:.0f} (±{e['chars']['sd']:.0f}) |{extra}")


print('| 묶음 | 영상 | 끝맺음 % (' + ' / '.join(CATS) + ') | ㅁ끝%(대사 포함) | 문장 길이 평균/중앙 | 구간% ≤15/16-30/31-50/51-80/81+ | 연결문 % · 개수 | 최장 문장 | 문장 최대 청크 | 문장 수 | 총 글자 |')
line('REF 전체(내레이션 29)', res['ref_all'])
line('REF 반말 영상만', res['ref_all_banmal'])
for c, nm in CTX_NAMES.items():
    rc = res['ref_ctx'][c]
    line(f'REF {c} {nm} [{len(rc["channels"])}채널]', rc['agg'])
for c in ('D', 'E'):
    line(f'REF 출연자 클립 {c}(내레이션 줄만)', res['ref_perf'][c]['agg'])
line('OURS 전체', res['ours_all'])
for c, nm in CTX_NAMES.items():
    line(f'OURS {c} {nm}', res['ours_ctx'][c]['agg'], f" 실제 청크 최대 {res['ours_ctx'][c]['actual_chunks_max']}")
for c in CTX_NAMES:
    print(c, res['ref_ctx'][c]['ids'], res['ref_ctx'][c]['channels'])
print()
KEYS = ['form_m_pct', 'dago_ham', 'len_mean', 'len_median', 'len_max', 'link_sent_pct', 'link_sent_n', 'link2_sent_n',
        'chunks_max', 'chunks_ge5_n', 'n_sent', 'chars']
def detail(name, a):
    if not a: return
    print('##', name, a['videos'])
    print('  끝맺음(1차) ' + ', '.join(f"{k} {a['end_'+k]['mean']}±{a['end_'+k]['sd']}" for k in CATS))
    print('  끝맺음(대사도 꼬리 모양) ' + ', '.join(f"{k} {a['form_'+k]['mean']}±{a['form_'+k]['sd']}" for k in CATS if k != '직접 인용'))
    print('  ' + ', '.join(f"{k} {a[k]['mean']}±{a[k]['sd']} (중앙 {a[k]['median']}, {a[k]['min']}~{a[k]['max']})" for k in KEYS))
detail('REF 전체', res['ref_all']); detail('REF 반말', res['ref_all_banmal'])
for c in CTX_NAMES:
    detail('REF ' + c, res['ref_ctx'][c]['agg'])
detail('OURS 전체', res['ours_all'])
for c in CTX_NAMES:
    detail('OURS ' + c, res['ours_ctx'][c]['agg'])
