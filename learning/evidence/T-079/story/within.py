# 같은 채널 안에서 배율 1위 영상 vs 나머지 중앙값 (채널 효과를 빼고 보기 위함)
import json, os, sys, statistics as st
from collections import defaultdict
D=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,D)
from skel_data import V
idx={r[0]:r for r in json.load(open(f'{D}/index.json',encoding='utf-8'))}
for v in V: v['ch']=idx[v['id']][1]; v['ratio']=idx[v['id']][3]
g=defaultdict(list)
for v in V: g[v['ch']].append(v)
feat=lambda v: dict(bridge=len(v['bridge']), rev=int(bool(v['rev'])), loops=v['loops'], flaw=int(v['flaw']), succ=int(bool(v['succ'])), fail=int(v['fail']), belief=int(bool(v['belief'])), plan=int(v['plan']>0), raise_=int(v['raise_']), prob=len(v['prob']))
wins=defaultdict(lambda:[0,0,0]); lines=[]
for ch,L in sorted(g.items()):
    if len(L)<2: continue
    L=sorted(L,key=lambda v:-v['ratio']); top=L[0]; rest=L[1:]
    ft=feat(top); fr={k:st.median([feat(v)[k] for v in rest]) for k in ft}
    lines.append(f"{ch} n={len(L)} top={top['id']}({top['ratio']}) vs rest median ratio {st.median([v['ratio'] for v in rest])}: "+', '.join(f"{k} {ft[k]} vs {fr[k]}" for k in ft))
    for k in ft:
        wins[k][0 if ft[k]>fr[k] else (1 if ft[k]==fr[k] else 2)]+=1
print('\n'.join(lines)); print('\n[top>rest, 같음, top<rest] 채널 수'); 
for k,w in wins.items(): print(k,w)
