"""T-121: join yt-dlp info + auto measurements + manual tags -> measurements.tsv, print summary stats.
Usage: python -I analyze.py <evidence_dir>"""
import csv, json, sys, statistics as st
from pathlib import Path
D = Path(sys.argv[1])
info = {}
for l in (D / "ref_info.tsv").read_text(encoding="utf-8").splitlines():
    p = l.split("\t")
    info[p[0]] = dict(views=int(p[1]), channel=p[2], subs=p[3], w=p[4], h=p[5], up=p[7], title=p[8])
tags = {r["id"]: r for r in csv.DictReader((D / "tags.tsv").open(encoding="utf-8"), delimiter="\t")}
# manual caption overrides where the auto zone caught on-video text instead of our-type captions (checked on contact sheets)
OVR = {"5lAWl5xw9o8": (1140, None), "NWHOPlPUfAE": (560, None), "op12ju1NBoo": (1340, None),
       "s0oe1rhw_AY": (None, None), "0Vgz1rM6RGQ": (1100, 64), "k1pS6j9HtEQ": (None, None)}
rows = []
for fn, grp in (("measure_refs.jsonl", "ref"), ("measure_ours.jsonl", "ours")):
    for l in (D / fn).read_text(encoding="utf-8").splitlines():
        x = json.loads(l); x["grp"] = grp
        if x["id"] in OVR:
            x["cap_top"], x["cap_ink_h"] = OVR[x["id"]]
            x["cap_override"] = 1
        x.update(info.get(x["id"], {}))
        t = tags.get(x["id"])
        if t:
            x.update(niche=t["niche"], layout=t["layout"], source=t["source"], cap_style=t["cap_style"], f0_hook=t["f0_hook"], note=t["note"])
        else:
            x.update(niche=x["id"][:3], layout="B(ours)", source="H")
        rows.append(x)
cols = ["grp", "id", "niche", "channel", "views", "subs", "up", "dur", "layout", "source", "dyn_area", "video_top", "video_bot",
        "cap_top", "cap_ink_h", "cap_lines", "cap_lines_p2", "cap_width", "cap_chars_est", "cap_yellow_share", "cap_changes_per10",
        "cuts_per10", "first_cut", "motion_in_video", "motion_first1_rel", "f0_text_share", "f0_mean_luma", "loop_sim", "cap_override",
        "f0_hook", "cap_style", "note", "title"]
with (D / "measurements.tsv").open("w", encoding="utf-8", newline="") as f:
    w = csv.writer(f, delimiter="\t")
    w.writerow(cols)
    for x in rows:
        w.writerow(["" if x.get(c) is None else x.get(c) for c in cols])

def q(v):
    v = sorted(v)
    if not v: return "n0"
    p = lambda k: v[min(len(v) - 1, int(round(k * (len(v) - 1))))]
    return f"n{len(v)} med {st.median(v):.2f} [p25 {p(.25):.2f} p75 {p(.75):.2f}]"
R = [x for x in rows if x["grp"] == "ref"]; O = [x for x in rows if x["grp"] == "ours"]
from collections import Counter
print("layout", Counter(x["layout"] for x in R), "source", Counter(x["source"] for x in R))
for n in "abc":
    print(n, Counter(x["layout"] for x in R if x["niche"] == n), Counter(x["source"] for x in R if x["niche"] == n))
print("layout x source", Counter((x["layout"], x["source"]) for x in R))
print("views by layout", {k: int(st.median([x["views"] for x in R if x["layout"] == k])) for k in set(x["layout"] for x in R)})
def g(sel, k): return [x[k] for x in sel if x.get(k) is not None]
groups = {"ref_all": R, "ref_F": [x for x in R if x["layout"] == "F"], "ref_band(B/T/W/L)": [x for x in R if x["layout"] != "F"],
          "ref_H/M_src": [x for x in R if x["source"] != "V"], "ours_ch1": [x for x in O if x["id"].startswith("ch1")],
          "ours_ch2": [x for x in O if x["id"].startswith("ch2")]}
for k in ["dur", "dyn_area", "video_top", "video_bot", "cap_top", "cap_ink_h", "cap_lines_p2", "cap_width", "cap_chars_est",
          "cap_changes_per10", "cuts_per10", "first_cut", "motion_in_video", "motion_first1_rel", "f0_text_share", "f0_mean_luma", "loop_sim"]:
    print(k)
    for gn, sel in groups.items():
        print("   ", gn, q(g(sel, k)))
