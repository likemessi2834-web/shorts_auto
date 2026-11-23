"""T-112 analysis: top (1M+) vs same-channel comp vs ours. Writes learning/evidence/T-112/{rows.tsv,stats.tsv}."""
import csv, json, re, sqlite3, sys
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from scipy.stats import mannwhitneyu, spearmanr

ROOT = Path(__file__).resolve().parents[3]
EV = ROOT / "learning" / "evidence" / "T-112"
VID = ROOT / "temp" / "T-112" / "vid"
NOW = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)

ours = json.loads((ROOT / "temp/T-112/_work/ours.json").read_text(encoding="utf-8"))
ours_map = {v: (f, c) for v, f, c in ours}
con = sqlite3.connect(ROOT / "data/shorts_db.sqlite")
perf = {}
for pid, views, vp, likes, v48 in con.execute("""select prod_id, views, viewed_pct, likes, views_48h from performance_metrics p
        where id=(select max(id) from performance_metrics q where q.prod_id=p.prod_id)"""):
    perf[pid] = (views, vp, likes, v48)

EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
rows = []
api = json.loads((EV / "ours_api.json").read_text(encoding="utf-8"))
for grp in ("top", "topold", "comp", "ours"):
    lines = []
    for mfile in (EV / f"measure_{grp}.jsonl", EV / f"measure_{grp}_p.jsonl"):
        if mfile.exists():
            lines += mfile.read_text(encoding="utf-8").splitlines()
    seen = set()
    for line in lines:
        if not line.strip():
            continue
        m = json.loads(line)
        if m["id"] in seen:  # two measuring runs may overlap; keep first
            continue
        seen.add(m["id"])
        info = json.loads((VID / grp / f"{m['id']}.info.json").read_text(encoding="utf-8"))
        r = dict(m)
        r["grp"] = "top" if grp == "topold" else grp
        t = info.get("title", "")
        r["title"] = t
        r["views"] = info.get("view_count")
        r["likes"] = info.get("like_count")
        r["comments"] = info.get("comment_count")
        if grp == "ours" and m["id"] in api:
            r["views"], r["likes"], r["comments"] = api[m["id"]]["views"], api[m["id"]]["likes"], api[m["id"]]["comments"]
        r["subs"] = info.get("channel_follower_count")
        up = info.get("upload_date")
        r["age_days"] = (NOW - datetime.strptime(up, "%Y%m%d").replace(tzinfo=timezone.utc)).days if up else None
        r["height"], r["fps"] = info.get("height"), info.get("fps")
        r["tags_n"] = len(info.get("tags") or [])
        r["category"] = (info.get("categories") or [""])[0]
        r["desc_len"] = len(info.get("description") or "")
        tc = re.sub(r"#\S+", "", t).strip()
        r["title_len"] = len(tc)
        r["title_hash"] = len(re.findall(r"#\S+", t))
        r["title_emoji"] = 1 if EMOJI.search(t) else 0
        r["title_excl_q"] = 1 if re.search(r"[!?！？]", tc) else 0
        r["title_promise"] = 1 if re.search(r"이유|비밀|비화|방법|비법|용도|꿀팁|노하우|아이디어|기밀|탄생", tc) else 0
        r["title_authority"] = 1 if re.search(r"사장님|기사님|주방장|장인|명장|전문가|본사|업체|반장|약사|교수|\d+년", tc) else 0
        r["title_imperative"] = 1 if re.search(r"하세요|마세요|하지 ?마|절대|무조건", tc) else 0
        r["title_quote"] = 1 if re.search(r"['‘’\"“”]", tc) else 0
        r["like_rate"] = round(r["likes"] / r["views"], 4) if r.get("likes") and r.get("views") else None
        r["comment_rate"] = round(r["comments"] / r["views"], 5) if r.get("comments") is not None and r.get("views") else None
        r["comment_per_like"] = round(r["comments"] / r["likes"], 3) if r.get("comments") is not None and r.get("likes") else None
        r["views_per_sub"] = round(r["views"] / r["subs"], 2) if r.get("subs") and r.get("views") else None
        if grp == "ours":
            f, c = ours_map.get(m["id"], ("", ""))
            r["folder"], r["acct"] = f, c
            p = perf.get(f)
            if p:
                r["studio_views"], r["viewed_pct"], _, r["views_48h"] = p
        rows.append(r)

keys = [k for k in rows[0] if k not in ("id", "grp", "title", "folder", "acct", "category")]
allk = sorted({k for r in rows for k in r})
with (EV / "rows.tsv").open("w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["grp", "id"] + [k for k in allk if k not in ("grp", "id")], delimiter="\t")
    w.writeheader()
    for r in rows:
        w.writerow(r)

NUM = [k for k in allk if all(isinstance(r.get(k), (int, float)) or r.get(k) is None for r in rows)
       and k not in ("grp", "id") and any(r.get(k) is not None for r in rows)]
T = [r for r in rows if r["grp"] == "top"]
C = [r for r in rows if r["grp"] == "comp"]
O = [r for r in rows if r["grp"] == "ours"]
Oexp = [r for r in O if (r.get("studio_views") or 0) >= 500]
out = []
for k in NUM:
    t = np.array([r[k] for r in T if r.get(k) is not None], float)
    c = np.array([r[k] for r in C if r.get(k) is not None], float)
    o = np.array([r[k] for r in O if r.get(k) is not None], float)
    if len(t) < 5 or len(o) < 5:
        continue
    p10, p25, p50, p75, p90 = np.percentile(t, [10, 25, 50, 75, 90])
    om = float(np.median(o))
    pct = float((t < om).mean() * 100 + (t == om).mean() * 50)
    below, above = int((o < p10).sum()), int((o > p90).sum())
    auc = p_tc = None
    if len(c) >= 5:
        u, p_tc = mannwhitneyu(t, c, alternative="two-sided")
        auc = u / (len(t) * len(c))
    u2, p_to = mannwhitneyu(t, o, alternative="two-sided")
    # within ours: spearman with viewed_pct (exposed only)
    pairs = [(r[k], r["viewed_pct"]) for r in Oexp if r.get(k) is not None and r.get("viewed_pct") is not None]
    rho = prho = None
    if len(pairs) >= 8 and np.std([a for a, _ in pairs]) > 0:
        rho, prho = spearmanr([a for a, _ in pairs], [b for _, b in pairs])
    out.append({"item": k, "n_top": len(t), "n_comp": len(c), "n_ours": len(o),
                "top_p10": round(p10, 3), "top_p25": round(p25, 3), "top_med": round(p50, 3), "top_p75": round(p75, 3), "top_p90": round(p90, 3),
                "comp_med": round(float(np.median(c)), 3) if len(c) else None, "ours_med": round(om, 3),
                "ours_min": round(float(o.min()), 3), "ours_max": round(float(o.max()), 3),
                "ours_pct_in_top": round(pct, 1), "ours_below_p10": below, "ours_above_p90": above,
                "auc_top_vs_comp": round(auc, 3) if auc is not None else None, "p_top_vs_comp": round(float(p_tc), 4) if p_tc is not None else None,
                "p_top_vs_ours": round(float(p_to), 5), "rho_ours_viewedpct": round(float(rho), 3) if rho is not None else None,
                "p_rho": round(float(prho), 4) if prho is not None else None, "n_rho": len(pairs)})
with (EV / "stats.tsv").open("w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0]), delimiter="\t")
    w.writeheader()
    for r in out:
        w.writerow(r)
print("rows", len(T), len(C), len(O), "exposed", len(Oexp))
for r in out:
    print(f"{r['item']:18} top {r['top_p25']}/{r['top_med']}/{r['top_p75']} comp {r['comp_med']} ours {r['ours_med']} "
          f"pct {r['ours_pct_in_top']} out {r['ours_below_p10']}/{r['ours_above_p90']} AUCtc {r['auc_top_vs_comp']} p {r['p_top_vs_comp']} "
          f"p_to {r['p_top_vs_ours']} rho {r['rho_ours_viewedpct']} ({r['p_rho']})")
cats = {}
for r in rows:
    cats.setdefault(r["grp"], {}).setdefault(r["category"], 0)
    cats[r["grp"]][r["category"]] += 1
print(cats)
