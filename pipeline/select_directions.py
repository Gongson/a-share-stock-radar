#!/usr/bin/env python3
"""Select at most five main directions from the latest theme-radar snapshot.

This is the V0.2.1 direction layer.  It uses the existing industry-radar
scores and adds the V0.2.1 fund-flow and concentration components.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import pickle
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT.parent
THEME_ROOT = WORKSPACE / "theme-radar"
DEFAULT_THEME = THEME_ROOT / "data" / "dashboard.json"
DEFAULT_RAW = THEME_ROOT / "data" / "cache" / "raw_snapshot.pkl.gz"
DEFAULT_OUT = ROOT / "data" / "directions.json"
ALLOWED_STATES = {"确认热点", "观察 / 升温"}
MIN_DIRECTION_MEMBERS = 15


def finite(x):
    return isinstance(x, (int, float, np.floating, np.integer)) and math.isfinite(float(x))


def load_snapshot(path: Path):
    with gzip.open(path, "rb") as f:
        return pickle.load(f)


def rank_pct(values: dict[str, float]) -> dict[str, float]:
    """Midrank percentile among finite values; higher = better."""
    items = [(k, float(v)) for k, v in values.items() if v is not None and math.isfinite(float(v))]
    n = len(items)
    if not items:
        return {}
    items.sort(key=lambda x: x[1])
    result = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(items[j + 1][1] - items[i][1]) < 1e-12:
            j += 1
        midrank = (i + j) / 2.0 + 1.0
        pct = (midrank - 0.5) / n
        for k in range(i, j + 1):
            result[items[k][0]] = pct
        i = j + 1
    return result


def build_memberships(dashboard, snapshot, asof):
    recs = snapshot["industryRecords"]
    l1 = defaultdict(set)
    l2 = defaultdict(set)
    for rec in recs:
        in_date = rec.get("in_date") or ""
        out_date = rec.get("out_date") or ""
        if in_date and in_date > asof:
            continue
        if out_date and out_date <= asof:
            continue
        code = rec["ts_code"]
        if not (code.endswith(".SH") or code.endswith(".SZ")):
            continue
        if rec.get("l1_name"):
            l1[(rec["l1_name"],)].add(code)
        if rec.get("l1_name") and rec.get("l2_name"):
            l2[(rec["l1_name"], rec["l2_name"])].add(code)
    concept_today = snapshot.get("conceptMembersRecent", {}).get(asof, {})
    members = {}
    for b in dashboard["baskets"]:
        if b["type"] == "concept":
            members[b["id"]] = set(concept_today.get(b["id"], []))
        elif b["type"] == "industry_l1":
            name = b["id"].split(":", 1)[1]
            members[b["id"]] = set(l1.get((name,), set()))
        elif b["type"] == "industry_l2":
            key = b["id"].split(":", 1)[1]
            if "|" in key:
                a, c = key.split("|", 1)
                members[b["id"]] = set(l2.get((a, c), set()))
    return members


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--theme-dashboard", type=Path, default=DEFAULT_THEME)
    parser.add_argument("--theme-raw", type=Path, default=DEFAULT_RAW)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    dashboard = json.loads(args.theme_dashboard.read_text(encoding="utf-8"))
    snapshot = load_snapshot(args.theme_raw)
    dates = snapshot["meta"]["dates"]
    asof = dates[-1]
    if str(dashboard["asOf"]).replace("-", "") != asof:
        raise RuntimeError(f"theme dashboard asOf={dashboard['asOf']} but raw snapshot asOf={asof}")

    codes = sorted({c for d in dates for c in snapshot["marketDays"][d]["codes"]})
    code_to_i = {c: i for i, c in enumerate(codes)}
    T, N = len(dates), len(codes)
    adj_px = np.full((T, N), np.nan, dtype=np.float64)
    amount = np.full((T, N), np.nan, dtype=np.float64)
    for i, day in enumerate(dates):
        m = snapshot["marketDays"][day]
        idx = np.asarray([code_to_i[c] for c in m["codes"]], dtype=np.int64)
        adj_px[i, idx] = np.asarray(m["close"], dtype=np.float64) * np.asarray(m["adj_factor"], dtype=np.float64)
        amount[i, idx] = np.asarray(m["amount"], dtype=np.float64)
    ret = np.full((T, N), np.nan, dtype=np.float64)
    ret[1:, :] = np.log(adj_px[1:, :] / adj_px[:-1, :])

    members = build_memberships(dashboard, snapshot, asof)
    baskets = dashboard["baskets"]
    # Primary theme clusters are the representative concept directions.
    for b in baskets:
        if b["type"] == "concept":
            b["_is_primary_theme"] = bool((b.get("cluster") or {}).get("primary"))
        else:
            b["_is_primary_theme"] = True

    # Direction-level inputs over the recent 10-day return window and 5-day flow window.
    ret_window = ret[T - 10 : T, :]
    big_flow = {}
    for s in dates[-5:]:
        big_flow[s] = snapshot.get("moneyflowByDate", {}).get(s, {})

    fbig_raw = {}
    tc_raw = {}
    valid_members = {}
    for b in baskets:
        m = {c for c in members.get(b["id"], set()) if c in code_to_i}
        valid_members[b["id"]] = m
        # Big-order net flow / amount over the latest five sessions.
        if m and len(big_flow) == 5:
            net = 0.0
            amt = 0.0
            for s in dates[-5:]:
                mf = big_flow.get(s, {})
                for c in m:
                    v = mf.get(c)
                    if isinstance(v, (int, float)) and math.isfinite(float(v)):
                        net += float(v)  # source unit: 万元
                # amount in the raw snapshot is in 千元.
                amt += float(np.nansum(amount[dates.index(s), [code_to_i[c] for c in m]]))
            # 万元 * 10 / 千元; scaling consistency only matters for the ratio.
            fbig_raw[b["id"]] = (net * 10.0 / amt) if amt > 0 and math.isfinite(net) else None
        else:
            fbig_raw[b["id"]] = None
        # 10-day cumulative log return contribution; current membership is used for this
        # short-window selection metric (membership snapshot limitation is documented).
        cols = [code_to_i[c] for c in m]
        if cols:
            seg = ret_window[:, cols]
            # Exclude names without a complete 10-day return history from the contribution.
            complete = np.all(np.isfinite(seg), axis=0)
            if complete.any():
                seg2 = seg[:, complete]
                contrib = np.sum(seg2, axis=0) / seg2.shape[1]
                positive = contrib[contrib > 0]
                if positive.size:
                    top3 = np.sort(positive)[-3:]
                    tc_raw[b["id"]] = float(np.sum(top3) / np.sum(positive))
                else:
                    tc_raw[b["id"]] = None
            else:
                tc_raw[b["id"]] = None
        else:
            tc_raw[b["id"]] = None

    # Percentiles within each radar basket type, using primary concept clusters for themes.
    type_values_fbig = defaultdict(dict)
    type_values_tc = defaultdict(dict)
    for b in baskets:
        if b["type"] == "concept" and not b["_is_primary_theme"]:
            continue
        if fbig_raw.get(b["id"]) is not None:
            type_values_fbig[b["type"]][b["id"]] = fbig_raw[b["id"]]
        if tc_raw.get(b["id"]) is not None:
            type_values_tc[b["type"]][b["id"]] = tc_raw[b["id"]]
    pct_fbig = {t: rank_pct(v) for t, v in type_values_fbig.items()}
    pct_tc = {t: rank_pct(v) for t, v in type_values_tc.items()}

    candidates = []
    for b in baskets:
        if b["type"] == "concept" and not b["_is_primary_theme"]:
            continue
        if b.get("state") not in ALLOWED_STATES:
            continue
        if (b.get("nEff") or 0) < MIN_DIRECTION_MEMBERS:
            continue
        if b["id"] not in valid_members or len(valid_members[b["id"]]) < MIN_DIRECTION_MEMBERS:
            continue
        s = b["S"]
        E = float(np.mean([s["R"], s["B"], s["L"], s["P"]])) / 100.0
        Fa = float(s["A"]) / 100.0
        pf = pct_fbig.get(b["type"], {}).get(b["id"])
        F = 0.5 * Fa + 0.5 * pf if pf is not None else None
        K = pct_tc.get(b["type"], {}).get(b["id"])
        R = float(b["C"]) / 100.0
        if F is None or K is None:
            continue
        score = 0.25 * (E + F + K + (1.0 - R))
        candidates.append({
            "id": b["id"],
            "name": b["name"],
            "fullName": b["fullName"],
            "type": b["type"],
            "typeLabel": b["typeLabel"],
            "groupLabel": b["groupLabel"],
            "state": b["state"],
            "Hot": b["Hot"],
            "S": s,
            "C": b["C"],
            "nEff": b.get("nEff"),
            "components": {"emotion": E, "funds": F, "concentration": K, "risk": R},
            "funds_bigflow": fbig_raw.get(b["id"]),
            "concentration_top3": tc_raw.get(b["id"]),
            "DirScore": score,
            "members": sorted(valid_members[b["id"]]),
        })
    candidates.sort(key=lambda x: x["DirScore"], reverse=True)

    # Overlap dedup, from high to low score.  concepts are clustered in the theme radar already;
    # this also merges an industry and a narrower theme when they share most constituents.
    selected = []
    overlap_info = []
    for c in candidates:
        max_overlap = 0.0
        overlap_with = None
        for s in selected:
            inter = len(set(c["members"]) & set(s["members"]))
            denom = min(len(c["members"]), len(s["members"]))
            ov = inter / denom if denom else 0.0
            if ov > max_overlap:
                max_overlap, overlap_with = ov, s["name"]
        overlap_info.append({"id": c["id"], "name": c["name"], "max_overlap": max_overlap, "overlap_with": overlap_with})
        if max_overlap >= 0.5:
            continue
        selected.append(c)
        if len(selected) == 5:
            break

    for rank, c in enumerate(selected, start=1):
        c["rank"] = rank
    out = {
        "asOf": f"{asof[:4]}-{asof[4:6]}-{asof[6:8]}",
        "generatedAt": snapshot["meta"].get("generatedAt"),
        "themeVersion": dashboard.get("version"),
        "method": "V0.2.1 direction layer F1-F8; provisional equal dimension weights; overlap threshold 0.50; no padding",
        "candidateCount": len(candidates),
        "candidateWeights": "emotion/funds/concentration/risk(health) = 0.25 each (prototype)",
        "minEffectiveMembers": MIN_DIRECTION_MEMBERS,
        "selected": [
            {k: v for k, v in c.items() if k != "members"} | {"memberCount": len(c["members"])}
            for c in selected
        ],
        "candidates": [
            {k: v for k, v in c.items() if k != "members"} | {"memberCount": len(c["members"])}
            for c in candidates
        ],
        "directionMembers": {c["id"]: c["members"] for c in selected},
        "overlapAudit": overlap_info,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[directions] asOf={asof} candidates={len(candidates)} selected={len(selected)}")
    for c in selected:
        print(
            f"  #{c['rank']} {c['fullName']} | {c['typeLabel']} | state={c['state']} | "
            f"Hot={c['Hot']} | E={c['components']['emotion']:.3f} F={c['components']['funds']:.3f} "
            f"K={c['components']['concentration']:.3f} R={c['components']['risk']:.3f} "
            f"DirScore={c['DirScore']:.4f} members={len(c['members'])}"
        )


if __name__ == "__main__":
    main()
