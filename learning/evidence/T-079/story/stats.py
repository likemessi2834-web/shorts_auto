# T-079: skel_data.py + index.json -> skeletons.md, stats.txt (같은 입력이면 같은 결과, 원자적 쓰기)
import json, os, statistics as st, sys
from collections import Counter, defaultdict
D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, D)
from skel_data import V
idx = {r[0]: r for r in json.load(open(f'{D}/index.json', encoding='utf-8'))}
CH = {'01년생 코인러': '짤한줌'}
for v in V:
    r = idx[v['id']]
    v['ch'] = CH.get(r[1], r[1]); v['cat'] = r[2]; v['ratio'] = r[3]; v['dur'] = r[5]; v['tone'] = r[6] == 'yt-sub'
assert len(V) == 72 and len({v['id'] for v in V}) == 72
out = []
P = out.append
def pct(a, n): return f'{a}/{n} ({round(100*a/n)}%)' if n else '0/0'
def med(xs):
    xs = [x for x in xs if x is not None]
    return (round(st.median(xs), 1), len(xs)) if xs else (None, 0)
def rel(v, k):
    return None if v.get(k) is None or not v['dur'] else v[k] / v['dur']
FMT = ['썰', '썰재연', '팁', '목록', '인물', '레시피', '1인칭']
groups = {'전체': V, '대본 40(T-072)': [v for v in V if v['tone']], '카드만 32': [v for v in V if not v['tone']]}
for f in FMT: groups[f] = [v for v in V if v['fmt'] == f]
groups['출연자 클립(P)'] = [v for v in V if v['mode'] == 'P']
groups['20배+'] = [v for v in V if v['ratio'] >= 20]
groups['10~20배'] = [v for v in V if 10 <= v['ratio'] < 20]
groups['5~10배'] = [v for v in V if 5 <= v['ratio'] < 10]
groups['5배 미만'] = [v for v in V if v['ratio'] < 5]
def block(name, G):
    n = len(G)
    P(f'\n## {name} (n={n}, 채널 {len({v["ch"] for v in G})})')
    if not n: return
    P('- 길이 중앙값 ' + str(med([v['dur'] for v in G])))
    for k in ['turn', 'peak', 'lc']:
        P(f'- {k} 초 중앙값 {med([v[k] for v in G])} / 비율 중앙값 {med([rel(v,k) for v in G])}')
    pk = Counter()
    for v in G:
        x = rel(v, 'peak')
        pk['없음' if x is None else ('처음0-20' if x < .2 else ('중간20-80' if x < .8 else '끝80-100'))] += 1
    P('- 피크 위치 ' + dict(pk).__repr__())
    P('- 주인공 ' + repr(Counter(v['hero'] for v in G).most_common()))
    pr = Counter()
    for v in G:
        L = set(v['prob']); pr['없음' if not L else ('겉만' if L == {'ext'} else ('속마음 포함' if 'int' in L and 'phil' not in L else ('당위 포함' if 'phil' in L else '기타')))] += 1
    P('- 문제 층 ' + repr(pr.most_common()) + f' | ext {sum("ext" in v["prob"] for v in G)} int {sum("int" in v["prob"] for v in G)} phil {sum("phil" in v["prob"] for v in G)}')
    P('- 안내자 ' + repr(Counter(v['guide'] for v in G).most_common()))
    P('- 계획 단계>0 ' + pct(sum(v['plan'] > 0 for v in G), n) + ' 단계 중앙값(>0) ' + str(med([v['plan'] for v in G if v['plan'] > 0])))
    P('- CTA ' + repr(Counter(v['cta'] for v in G).most_common()))
    P('- 실패의 대가 ' + pct(sum(v['fail'] for v in G), n) + ' | 성공한 모습 ' + repr(Counter(v['succ'] or '없음' for v in G).most_common()))
    bl = Counter(len(v['bridge']) for v in G)
    P('- 깨달음 다리 단계 수 ' + repr(sorted(bl.items())) + ' | 각 단계 ' + repr({c: sum(c in v['bridge'] for v in G) for c in 'BWXNE'}))
    P('- 잘못된 믿음 ' + repr(Counter(v['belief'] or '없음' for v in G).most_common()))
    P('- 악당 ' + repr(Counter(v['vil'] or '없음' for v in G).most_common()))
    P('- 판 키우기 ' + pct(sum(v['raise_'] for v in G), n))
    rv = Counter(x for v in G for x in v['rev']); P('- 반전 종류 ' + repr(rv.most_common()) + ' | 반전 없음 ' + str(sum(not v['rev'] for v in G)))
    P('- 열린 고리 수 ' + repr(sorted(Counter(v['loops'] for v in G).items())) + ' 중앙값 ' + str(med([v['loops'] for v in G])))
    P('- 약점 노출 ' + pct(sum(v['flaw'] for v in G), n) + ' | 큰 숫자 먼저 ' + pct(sum(v['anc'] for v in G), n))
    P('- 사회적 증거 ' + repr(Counter(x for v in G for x in v['sp']).most_common()) + ' 없음 ' + str(sum(not v['sp'] for v in G)))
    P('- 권위 ' + repr(Counter(x for v in G for x in v['au']).most_common()) + ' 없음 ' + str(sum(not v['au'] for v in G)))
    dv = Counter(x for v in G for x in v['dev'])
    P('- 틀 밖 장치 ' + repr([(k, c, len({v['ch'] for v in G if k in v['dev']})) for k, c in dv.most_common()]))
for k, G in groups.items(): block(k, G)
tmp = f'{D}/stats.txt.tmp'; open(tmp, 'w', encoding='utf-8').write('\n'.join(out) + '\n'); os.replace(tmp, f'{D}/stats.txt')
# skeletons.md
L = ['# T-079 상위 레퍼런스 72개 스토리·심리 뼈대 (시간순)', '',
     '- 근거: `temp/T-079/story/dossier/<id>.md`(자막 시각 + 카드 2절 구간·wow 표). 대본 있는 40개는 `temp/T-072/tone/raw`(유튜브 자막 큐 시작 [측정]), 카드만 있는 32개는 `_measure` whisper 구간 시작 [측정]. ClEzbmmZOAc는 전사 없음 → 카드 구간표만.',
     '- 괄호 안 단계 이름(열린 고리·예측 깨기·잘못된 믿음 등)은 모두 [해석]. 태그 정의는 `skel_data.py` 머리말. 배율 = DB `outlier_ratio` [공개, 수집 2026-10-27/11-12 — criteria C-06 계산식 차이 주의].',
     '- 포맷: 썰(전언 요약) / 썰재연(대사·캡처 재연) / 팁(한 가지 방법) / 목록(N가지) / 인물(연예인 발언) / 레시피 / 1인칭(경험담). **P = 출연자 본인 클립 위주**.', '',
     '| # | 영상ID | 채널 | 배율 | 길이 | 포맷 | 뼈대 |', '|---|---|---|---|---|---|---|']
for i, v in enumerate(sorted(V, key=lambda v: -v['ratio']), 1):
    L.append(f"| {i} | {v['id']} | {v['ch']} | {v['ratio']} | {v['dur']:.0f}초 | {v['fmt']}{' (P)' if v['mode']=='P' else ''} | {v['skel']} |")
tmp = f'{D}/skeletons.md.tmp'; open(tmp, 'w', encoding='utf-8').write('\n'.join(L) + '\n'); os.replace(tmp, f'{D}/skeletons.md')
print('ok', len(V))
