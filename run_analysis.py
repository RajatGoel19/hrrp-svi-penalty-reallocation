"""
Run every analysis reported in the paper and write the results to outputs/.

    python run_analysis.py            # full run (2,000 county bootstrap resamples)
    python run_analysis.py --quick    # 200 resamples, for a fast check

Writes outputs/results.json (every number quoted in the paper) and
outputs/tables/*.csv. Figures are drawn by make_figures.py from those tables.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

import hrrp_analysis as A
import hrrp_data as D
import hrrp_sim as H

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs"
TAB = OUT / "tables"
FY2025 = ROOT / "data" / "raw" / "fy2025" / "FY2025_Final_Rule_Supplemental_File.xlsx"
PO_MIN_SHARE = 0.90        # minimum share of a hospital's HSAF cases that must map to a county with SVI
PCTS = [1, 5, 10, 25, 50, 75, 90, 95, 99]


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def clean(o):
    """Make numpy / pandas objects JSON-serialisable."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, pd.DataFrame):
        return clean(o.reset_index().to_dict(orient="records"))
    if isinstance(o, pd.Series):
        return clean(o.to_dict())
    return o


def yardstick(res: pd.DataFrame, svi_q: pd.Series, dual_pg: pd.Series) -> dict:
    """Common summary of any design, read off the hospital-county SVI fifths (q) and
    CMS's dual-proportion peer groups (pg): lowest and highest group of each."""
    base = res["weight"] * res["red_obs"]
    tot = float(base.sum())
    out = {}
    for prefix, key in (("q", svi_q.reindex(res.index)), ("pg", dual_pg.reindex(res.index))):
        for k in (1, 5):
            sel = key == k
            out[f"{prefix}{k}_n"] = int(sel.sum())
            out[f"{prefix}{k}_mean_delta_pp"] = float(res.loc[sel, "delta_pp"].mean())
            out[f"{prefix}{k}_net_usd"] = float(res.loc[sel, "delta_usd"].sum())
            out[f"{prefix}{k}_net_share_total"] = float(res.loc[sel, "delta_usd"].sum() / tot)
            out[f"{prefix}{k}_net_share_own"] = float(res.loc[sel, "delta_usd"].sum() / base[sel].sum())
            out[f"{prefix}{k}_pct_lower"] = float((res.loc[sel, "direction"] == "lower").mean() * 100)
            out[f"{prefix}{k}_pct_higher"] = float((res.loc[sel, "direction"] == "higher").mean() * 100)
    return out


def design_summary(name: str, res: pd.DataFrame, svi_q: pd.Series, dual_pg: pd.Series) -> dict:
    t = A.totals(res)
    row = {"design": name, "n": t["n"], "n_groups": int(res["group"].nunique()),
           "neutrality": t["neutrality"], "total_obs": t["total_obs"], "total_cf": t["total_cf"],
           "gross_share": t["gross_share"], "net_between_share": t["net_share"],
           "pen_obs": t["pen_obs"], "pen_cf": t["pen_cf"], "status_changed": t["status_changed"],
           "newly_penalized": t["newly_penalized"], "no_longer_penalized": t["no_longer_penalized"],
           "pct_any_change": float((res["direction"] != "same").mean() * 100),
           "spearman_obs_cf": float(res[["red_obs", "red_cf"]].corr(method="spearman").iloc[0, 1]),
           "abs_change_ge_010pp": float((res["delta_pp"].abs() >= 0.10).mean())}
    row.update(yardstick(res, svi_q, dual_pg))
    return row


def bootstrap_gap(boot: dict, summary: dict) -> float:
    """Largest difference between the bootstrap's unresampled pass and the reported estimates.

    county_bootstrap rebuilds the current design from the hospitals it is given, so on the
    full data it must return the published reductions and therefore the same estimates as
    simulate(). A gap means the two code paths have drifted apart.
    """
    e = boot["estimate"]
    gaps = [abs(e["gross_share"] - summary["gross_share"]), abs(e["status_changed"] - summary["status_changed"])]
    for prefix, lab in (("q", "by_index_fifth"), ("pg", "by_dual_group")):
        for k in (1, 5):
            gaps.append(abs(e[lab][k]["net_share_own"] - summary[f"{prefix}{k}_net_share_own"]))
            gaps.append(abs(e[lab][k]["mean_delta_pp"] - summary[f"{prefix}{k}_mean_delta_pp"]))
    gap = float(max(gaps))
    if gap > 1e-8:
        raise RuntimeError(f"bootstrap estimate differs from the reported estimate by {gap:.3g} ({summary['design']})")
    return gap


def paired_difference(a: dict, b: dict, path: tuple) -> dict:
    """Difference (a minus b) in one quantity between two designs bootstrapped on the same resamples.

    Both bootstraps must come from frames with the same hospitals and the same seed, so that
    draw i of one is the same set of counties as draw i of the other.
    """
    key = path if len(path) > 1 else (path[0],)
    da, db = a["_draws"][key], b["_draws"][key]
    ea, eb = a["estimate"], b["estimate"]
    for part in path:
        ea, eb = ea[part], eb[part]
    diff = da - db
    sd = float(np.nanstd(diff, ddof=1))
    return {"estimate": float(ea - eb), "se": sd, "lo": float(ea - eb - A.Z95 * sd), "hi": float(ea - eb + A.Z95 * sd),
            "percentile": [float(np.nanpercentile(diff, 2.5)), float(np.nanpercentile(diff, 97.5))],
            "share_opposite_sign": float((np.sign(diff) != np.sign(ea - eb)).mean())}


def group_table(res: pd.DataFrame, by=None) -> pd.DataFrame:
    """Per-group results plus each group's baseline penalties and net change in dollars."""
    key = res["group"] if by is None else pd.Series(np.asarray(by), index=res.index)
    t = A.by_group(res, key)
    base = (res["weight"] * res["red_obs"]).groupby(key).sum()
    t["base_usd_m"] = base / 1e6
    t["net_pct_of_own"] = t["net_usd_m"] / t["base_usd_m"] * 100
    t["net_pct_of_total"] = t["net_usd_m"] * 1e6 / float(base.sum()) * 100
    return t


# ----------------------------------------------------------------------------
# 1. validation against the published file
# ----------------------------------------------------------------------------
def validate(df: pd.DataFrame) -> dict:
    N, E, M, Dr, EL = H.matrices(df)
    nu = df["neutrality"].to_numpy(float)
    paf = df["paf"].to_numpy(float)
    red = H.reduction(nu, H.excess(E, Dr, M, EL))
    diff = np.abs(np.round(1 - red, H.PAF_DECIMALS) - paf)
    out = {"n_hospitals": int(len(df)),
           "paf_reproduced": int((diff < 5e-5).sum()),
           "paf_max_abs_diff": float(diff.max()),
           "penalized_published": float((paf < 1).mean()),
           "penalized_reproduced": float(H.is_penalized(red).mean()),
           "status_agree": int((H.is_penalized(red) == (paf < 1)).sum())}

    # peer-group medians: every reported ERR vs. only eligible ERRs
    pg = df["peer_group"].to_numpy(float)
    g = np.where(np.isfinite(pg), pg, -1).astype(int)
    med_all = H.group_medians(E, g)
    med_elig = H.group_medians(np.where(EL, E, np.nan), g)
    n_cells = ok_all = ok_elig = 0
    max_all = 0.0
    for k in np.unique(g[g >= 0]):
        rows = g == k
        for j in range(E.shape[1]):
            pub = M[rows, j]
            pub = pub[np.isfinite(pub)]
            if not pub.size:
                continue
            n_cells += 1
            d_all = abs(float(med_all[rows, j][0]) - float(pub[0]))
            d_el = abs(float(med_elig[rows, j][0]) - float(pub[0]))
            max_all = max(max_all, d_all)
            ok_all += d_all < 5e-7
            ok_elig += d_el < 5e-7
    out.update({"median_cells": n_cells, "medians_reproduced_all_reported": int(ok_all),
                "medians_reproduced_eligible_only": int(ok_elig), "median_max_abs_diff": max_all})

    # peer groups are fifths of hospitals by dual proportion
    gq = H.quantile_groups(df["dual_proportion"].to_numpy(float), 5)
    out["peer_groups_reproduced"] = int((gq == g).sum())
    out["peer_group_sizes"] = clean(pd.Series(g).value_counts().sort_index())

    # per-measure penalty indicators
    comp = EL & np.isfinite(E) & np.isfinite(M) & (E > M)
    n_ind = ok_ind = 0
    for j, tag in enumerate(H.TAGS):
        pub = df["pen_" + tag]
        has = pub.notna().to_numpy()
        n_ind += int(has.sum())
        ok_ind += int((pub[has].astype(bool).to_numpy() == comp[has, j]).sum())
    out.update({"indicators": n_ind, "indicators_reproduced": ok_ind})

    # neutrality modifier implied by each proxy payment base (CMS rule: stratified
    # savings equal the savings from the unstratified method, threshold ERR = 1)
    exc_strat = H.excess(E, Dr, M, EL)
    exc_flat = H.excess(E, Dr, np.ones_like(M), EL)
    out["neutrality_published"] = float(np.nanmedian(nu))
    implied = {}
    for label, col in [("medicare_payments", "pay"), ("total_cases", "total_cases"), ("equal", None)]:
        w = np.ones(len(df)) if col is None else df[col].to_numpy(float)
        ok = np.isfinite(w) & (w > 0)
        target = float((w[ok] * np.minimum(H.PENALTY_CAP, exc_flat[ok])).sum())
        implied[label] = {"n": int(ok.sum()), "modifier": H.solve_neutrality(exc_strat[ok], w[ok], target)}
    out["neutrality_implied"] = implied

    # what omitting the 25-discharge rule does (the error in the earlier version)
    red_old = H.reduction(nu, H.excess(E, Dr, M, np.ones_like(EL, dtype=bool)))
    d_old = np.abs(np.round(1 - red_old, H.PAF_DECIMALS) - paf)
    out["without_eligibility_rule"] = {
        "mae": float(d_old.mean()), "within_0005": float((np.round(d_old, H.PAF_DECIMALS) <= 0.0005).mean()),
        "n_status_disagree": int((H.is_penalized(red_old) != (paf < 1)).sum()),
        "penalized_share": float(H.is_penalized(red_old).mean())}
    out["n_hosp_no_eligible_measure"] = int((EL & np.isfinite(E)).sum(axis=1).__eq__(0).sum())
    out["n_measure_results_reported"] = int(np.isfinite(E).sum())
    out["n_measure_results_ineligible"] = int((np.isfinite(E) & ~EL).sum())
    return out


# ----------------------------------------------------------------------------
# 2. cohort
# ----------------------------------------------------------------------------
def cohort_tables(df: pd.DataFrame) -> dict:
    d = df.copy()
    d["red_pp"] = (1 - d["paf"]) * 100
    d["penalized"] = d["paf"] < 1
    d["in_cohort"] = d["svi_overall"].notna() & d["pay"].notna() & (d["pay"] > 0)

    def desc(x):
        return pd.Series({"n": len(x), "dual_proportion_mean": x["dual_proportion"].mean(),
                          "dual_proportion_median": x["dual_proportion"].median(),
                          "reduction_pp_mean": x["red_pp"].mean(), "penalized_pct": x["penalized"].mean() * 100,
                          "total_cases_median": x["total_cases"].median(),
                          "facility_err_mean": x["mean_err"].mean(),
                          "n_no_eligible_measure": int((x["n_eligible_measures"] == 0).sum())})
    inc = d.groupby("in_cohort").apply(desc, include_groups=False)
    inc.to_csv(TAB / "included_vs_excluded.csv")

    # audit of the name-based county linkage: is the assigned county one of the
    # counties the Census relationship file lists for the hospital's ZIP code?
    audit = {"n_checked": 0, "n_consistent": 0}
    zfile = D.EXT / "census_zcta_county" / "tab20_zcta520_county20_natl.txt"
    if zfile.exists():
        z = pd.read_csv(zfile, sep="|", dtype=str, encoding="utf-8-sig")
        z = z[z["GEOID_ZCTA5_20"].notna() & z["GEOID_COUNTY_20"].notna()]
        pairs = set(zip(z["GEOID_ZCTA5_20"], z["GEOID_COUNTY_20"]))
        a = d[(d["link_method"] == "county_name") & d["zip"].isin(set(z["GEOID_ZCTA5_20"]))]
        audit = {"n_checked": int(len(a)),
                 "n_consistent": int(sum((zp, f) in pairs for zp, f in zip(a["zip"], a["county_fips"])))}
    return {"n_all": int(len(d)), "n_svi": int(d["svi_overall"].notna().sum()),
            "n_pay": int(d["pay"].notna().sum()), "n_cohort": int(d["in_cohort"].sum()),
            "link_method": clean(d["link_method"].fillna("unlinked").value_counts()),
            "link_audit": audit,
            "link_conflicts": {"n": int(d["county_conflict"].sum()),
                               "n_reassigned": int((d["link_method"] == "reassigned").sum()),
                               "kept_named_county": sorted(d.loc[d["county_conflict"] & (d["link_method"] != "reassigned"), "ccn"])},
            "n_cohort_with_facility_err": int(d.loc[d["in_cohort"], "mean_err"].notna().sum()),
            "reassigned": clean(d.loc[d["link_method"] == "reassigned", ["ccn", "state", "county_name", "county_fips_named",
                                                                          "county_fips", "svi_county_name", "svi_overall"]]),
            "n_counties_cohort": int(d.loc[d["in_cohort"], "county_fips"].nunique()),
            "n_counties_multi_hospital": int((d.loc[d["in_cohort"]].groupby("county_fips").size() > 1).sum()),
            "share_hospitals_in_multi_hospital_counties": float(
                d.loc[d["in_cohort"]].groupby("county_fips")["ccn"].transform("size").gt(1).mean()),
            "included_vs_excluded": clean(inc)}


def characteristics(df: pd.DataFrame, res: pd.DataFrame) -> pd.DataFrame:
    d = df.loc[res.index].copy()
    d["red_pp"] = res["red_obs"] * 100
    d["pen"] = res["pen_obs"]
    d["svi_po"] = d["svi_po"].where(d["po_mapped_share"] >= PO_MIN_SHARE)      # same coverage rule as the analysis
    g = d.groupby("svi_q")
    t = pd.DataFrame({
        "n_hospitals": g.size(),
        "n_counties": g["county_fips"].nunique(),
        "svi_min": g["svi_overall"].min(), "svi_max": g["svi_overall"].max(),
        "svi_median": g["svi_overall"].median(),
        "dual_proportion_median": g["dual_proportion"].median(),
        "dual_p25": g["dual_proportion"].quantile(0.25), "dual_p75": g["dual_proportion"].quantile(0.75),
        "pct_in_top_dual_group": g["peer_group"].apply(lambda s: (s == 5).mean() * 100),
        "facility_err_mean": g["mean_err"].mean(),
        "penalized_pct": g["pen"].mean() * 100,
        "reduction_pp_mean": g["red_pp"].mean(),
        "medicare_payments_usd_m": g["pay"].sum() / 1e6,
        "total_cases_median": g["total_cases"].median(),
        "own_county_share_median": g["own_county_share"].median(),
        "svi_po_median": g["svi_po"].median(),
        "pct_northeast": g["region"].apply(lambda s: (s == "Northeast").mean() * 100),
        "pct_midwest": g["region"].apply(lambda s: (s == "Midwest").mean() * 100),
        "pct_south": g["region"].apply(lambda s: (s == "South").mean() * 100),
        "pct_west": g["region"].apply(lambda s: (s == "West").mean() * 100),
        "pct_nonprofit": g["ownership_cat"].apply(lambda s: (s == "Nonprofit").mean() * 100),
        "pct_forprofit": g["ownership_cat"].apply(lambda s: (s == "For-profit").mean() * 100),
        "pct_government": g["ownership_cat"].apply(lambda s: (s == "Government").mean() * 100),
    })
    allrow = pd.DataFrame({
        "n_hospitals": [len(d)], "n_counties": [d["county_fips"].nunique()],
        "svi_min": [d["svi_overall"].min()], "svi_max": [d["svi_overall"].max()],
        "svi_median": [d["svi_overall"].median()],
        "dual_proportion_median": [d["dual_proportion"].median()],
        "dual_p25": [d["dual_proportion"].quantile(0.25)], "dual_p75": [d["dual_proportion"].quantile(0.75)],
        "pct_in_top_dual_group": [(d["peer_group"] == 5).mean() * 100],
        "facility_err_mean": [d["mean_err"].mean()], "penalized_pct": [d["pen"].mean() * 100],
        "reduction_pp_mean": [d["red_pp"].mean()], "medicare_payments_usd_m": [d["pay"].sum() / 1e6],
        "total_cases_median": [d["total_cases"].median()],
        "own_county_share_median": [d["own_county_share"].median()], "svi_po_median": [d["svi_po"].median()],
        "pct_northeast": [(d["region"] == "Northeast").mean() * 100],
        "pct_midwest": [(d["region"] == "Midwest").mean() * 100],
        "pct_south": [(d["region"] == "South").mean() * 100], "pct_west": [(d["region"] == "West").mean() * 100],
        "pct_nonprofit": [(d["ownership_cat"] == "Nonprofit").mean() * 100],
        "pct_forprofit": [(d["ownership_cat"] == "For-profit").mean() * 100],
        "pct_government": [(d["ownership_cat"] == "Government").mean() * 100]}, index=["All"])
    return pd.concat([t, allrow])


# ----------------------------------------------------------------------------
# 3. main design and its detail
# ----------------------------------------------------------------------------
def main_design(df: pd.DataFrame, reps: int, tag: str = "") -> dict:
    g = A.groups_quantile(df, "svi_overall")
    res = A.simulate(df, g, "pay")
    svi_q = pd.Series(g, index=df.index)
    info = df.loc[res.index]
    dual_pg = df["peer_group"]
    out = {"summary": design_summary("SVI fifths", res, svi_q, dual_pg)}

    by_svi = group_table(res)
    by_dual = group_table(res, info["peer_group"].astype(int))
    by_svi.to_csv(TAB / f"main_by_svi_fifth{tag}.csv")
    by_dual.to_csv(TAB / f"main_by_dual_peer_group{tag}.csv")
    out["by_svi_fifth"] = clean(by_svi)
    out["by_dual_peer_group"] = clean(by_dual)

    ct = pd.DataFrame({"svi_q": res["group"], "dual_pg": info["peer_group"].astype(int),
                       "delta_pp": res["delta_pp"], "delta_usd": res["delta_usd"],
                       "lower": res["direction"] == "lower", "higher": res["direction"] == "higher"})
    cross = ct.groupby(["svi_q", "dual_pg"]).agg(n=("delta_pp", "size"), mean_delta_pp=("delta_pp", "mean"),
                                                 net_usd_m=("delta_usd", lambda s: s.sum() / 1e6),
                                                 pct_lower=("lower", lambda s: s.mean() * 100),
                                                 pct_higher=("higher", lambda s: s.mean() * 100))
    cross.to_csv(TAB / f"main_cross_svi_by_dual{tag}.csv")
    out["cross_svi_by_dual"] = clean(cross)
    out["same_fifth_share"] = float((ct["svi_q"] == ct["dual_pg"]).mean())
    out["spearman_svi_dual"] = float(info[["svi_overall", "dual_proportion"]].corr(method="spearman").iloc[0, 1])
    out["pearson_svi_dual"] = float(info[["svi_overall", "dual_proportion"]].corr().iloc[0, 1])

    out["trend"] = A.trend(res, info["svi_overall"].to_numpy(float), info["county_fips"].to_numpy())
    d = res["delta_pp"].to_numpy(float)
    out["delta_pp_percentiles"] = {str(p): float(np.percentile(d, p)) for p in PCTS}
    out["delta_pp_min"], out["delta_pp_max"] = float(d.min()), float(d.max())
    out["direction_counts"] = clean(res["direction"].value_counts())
    out["abs_change_ge_005pp"] = float((np.abs(d) >= 0.05).mean())
    out["abs_change_ge_010pp"] = float((np.abs(d) >= 0.10).mean())
    out["delta_usd_percentiles"] = {str(p): float(np.percentile(res["delta_usd"], p)) for p in PCTS}
    out["delta_usd_min"], out["delta_usd_max"] = float(res["delta_usd"].min()), float(res["delta_usd"].max())

    # scale of the program in this cohort
    pen = res["pen_obs"]
    base = res["weight"] * res["red_obs"]
    out["scale"] = {"total_penalties_usd": float(base.sum()),
                    "mean_reduction_pp_all": float(res["red_obs"].mean() * 100),
                    "mean_reduction_pp_penalized": float(res.loc[pen, "red_obs"].mean() * 100),
                    "median_reduction_pp_penalized": float(res.loc[pen, "red_obs"].median() * 100),
                    "median_penalty_usd_penalized": float(base[pen].median()),
                    "mean_penalty_usd_penalized": float(base[pen].mean()),
                    "n_at_cap": int((res["red_obs"] >= H.PENALTY_CAP - 1e-12).sum()),
                    "total_medicare_payments_usd": float(res["weight"].sum())}

    # hospitals whose penalty status changes
    new = ~res["pen_obs"] & res["pen_cf"]
    gone = res["pen_obs"] & ~res["pen_cf"]
    sw = new | gone
    out["status"] = {
        "newly_penalized": int(new.sum()), "no_longer_penalized": int(gone.sum()),
        "newly_by_svi_fifth": clean(res.loc[new, "group"].value_counts().sort_index()),
        "no_longer_by_svi_fifth": clean(res.loc[gone, "group"].value_counts().sort_index()),
        "newly_cf_reduction_pp_median": float(res.loc[new, "red_cf"].median() * 100) if new.any() else None,
        "newly_cf_reduction_pp_max": float(res.loc[new, "red_cf"].max() * 100) if new.any() else None,
        "no_longer_obs_reduction_pp_median": float(res.loc[gone, "red_obs"].median() * 100) if gone.any() else None,
        "no_longer_obs_reduction_pp_max": float(res.loc[gone, "red_obs"].max() * 100) if gone.any() else None,
        "switchers_abs_delta_pp_median": float(res.loc[sw, "delta_pp"].abs().median()) if sw.any() else None,
        "switchers_abs_delta_usd_median": float(res.loc[sw, "delta_usd"].abs().median()) if sw.any() else None,
        "switchers_total_cases_median": float(info.loc[sw, "total_cases"].median()) if sw.any() else None,
        "others_total_cases_median": float(info.loc[~sw, "total_cases"].median()),
        "switchers_below_cohort_median_cases": float((info.loc[sw, "total_cases"] < info["total_cases"].median()).mean()) if sw.any() else None}

    out["bootstrap"] = A.county_bootstrap(df, lambda f: A.groups_quantile(f, "svi_overall"), "pay", reps=reps, return_draws=True)
    out["bootstrap_estimate_gap"] = bootstrap_gap(out["bootstrap"], out["summary"])
    info = info.assign(svi_po=info["svi_po"].where(info["po_mapped_share"] >= PO_MIN_SHARE))     # coverage rule, as in the analysis
    keep = res.join(info[["svi_overall", "svi_po", "dual_proportion", "peer_group", "county_fips", "state",
                          "region", "total_cases", "mean_err"]])
    keep.to_csv(TAB / f"hospital_level_results{tag}.csv", index=False)
    return out, res, svi_q


# ----------------------------------------------------------------------------
# 4. alternative designs and sensitivity analyses
# ----------------------------------------------------------------------------
def alternative_designs(df: pd.DataFrame, svi_q: pd.Series, res_main: pd.DataFrame) -> pd.DataFrame:
    dual_pg = df["peer_group"]
    rows = [design_summary("SVI fifths of hospitals (main)", res_main, svi_q, dual_pg)]

    def add(name, groups, weight="pay", neutral=True, frame=None):
        f = df if frame is None else frame
        r = A.simulate(f, groups, weight, neutral)
        rows.append(design_summary(name, r, svi_q, dual_pg))
        return r

    # replace versus supplement
    r_sup = add("Supplement: dual fifths split at SVI median (10 groups)", A.groups_dual_by_index_half(df))
    group_table(r_sup, svi_q.reindex(r_sup.index)).to_csv(TAB / "supplement_by_svi_fifth.csv")
    group_table(r_sup, dual_pg.reindex(r_sup.index).astype(int)).to_csv(TAB / "supplement_by_dual_peer_group.csv")
    add("Composite of dual and SVI percentile ranks (5 groups)", A.groups_composite(df))
    # group definition
    add("SVI cut at fixed national fifths (0.2 to 0.8)", A.groups_fixed_fifths(df))
    add("SVI thirds", A.groups_quantile(df, "svi_overall", 3))
    add("SVI tenths", A.groups_quantile(df, "svi_overall", 10))
    # SVI themes
    for col, lab in [("svi_t1", "socioeconomic status"), ("svi_t2", "household characteristics"),
                     ("svi_t3", "racial and ethnic minority status"), ("svi_t4", "housing type and transportation")]:
        add(f"SVI theme: {lab}", A.groups_quantile(df, col))
    if df["adi_county"].notna().any():
        add("Area Deprivation Index, county median of block groups", A.groups_quantile(df, "adi_county"))
    # payment base and neutrality
    g = svi_q.to_numpy()
    add("SVI fifths, weights = total Medicare cases (all linked hospitals)", g, weight="total_cases")
    f = df.copy()
    f["one"] = 1.0
    add("SVI fifths, equal weights", g, weight="one", frame=f)
    add("SVI fifths, published neutrality modifier kept (not budget neutral)", g, neutral=False)
    # benchmark for scale: no peer grouping at all (every linked hospital compared with one national median)
    add("One national group (no peer grouping)", np.where(svi_q.to_numpy() >= 0, 1, -1))
    t = pd.DataFrame(rows)
    t.to_csv(TAB / "designs_and_sensitivity.csv", index=False)
    return t


def patient_origin(df: pd.DataFrame, svi_q: pd.Series) -> dict:
    out = {}
    ok = df["svi_po"].notna() & (df["po_mapped_share"] >= PO_MIN_SHARE) & df["svi_overall"].notna()
    sub = df[ok].copy()
    out["n_with_index"] = int(df["svi_po"].notna().sum())
    out["n_meeting_coverage"] = int(ok.sum())
    out["n_cohort"] = int((ok & df["pay"].notna()).sum())
    out["excluded_by_state"] = clean(df[df["svi_overall"].notna() & ~ok]["state"].fillna("NA").value_counts().head(8))
    oc = df.loc[df["own_county_share"].notna(), "own_county_share"]
    out["own_county_share"] = {"n": int(oc.size), "median": float(oc.median()), "p25": float(oc.quantile(0.25)),
                               "p75": float(oc.quantile(0.75)), "share_below_half": float((oc < 0.5).mean())}
    diff = (sub["svi_po"] - sub["svi_overall"])
    out["pearson"] = float(sub[["svi_po", "svi_overall"]].corr().iloc[0, 1])
    out["spearman"] = float(sub[["svi_po", "svi_overall"]].corr(method="spearman").iloc[0, 1])
    out["abs_diff_median"] = float(diff.abs().median())
    out["abs_diff_p90"] = float(diff.abs().quantile(0.9))
    out["abs_diff_gt_010"] = float((diff.abs() > 0.10).mean())

    g_po = A.groups_quantile(sub, "svi_po")
    g_co = A.groups_quantile(sub, "svi_overall")
    out["same_fifth"] = float((g_po == g_co).mean())
    out["within_one_fifth"] = float((np.abs(g_po - g_co) <= 1).mean())
    pd.crosstab(pd.Series(g_co, name="hospital_county_fifth"), pd.Series(g_po, name="patient_origin_fifth")
                ).to_csv(TAB / "patient_origin_fifth_agreement.csv")
    q_same = svi_q                                    # same yardstick as every other design: fifths of all linked hospitals
    hs_ccn = D.load_hsaf()
    in_file = set(hs_ccn["ccn"])
    with_pub = set(hs_ccn.loc[hs_ccn["cases"].notna(), "ccn"])
    linked = df[df["svi_overall"].notna()]
    has_pub = linked["ccn"].isin(with_pub)
    low = has_pub & ~(linked["po_mapped_share"] >= PO_MIN_SHARE)
    out["missing_reason"] = {"not_in_file": int((~linked["ccn"].isin(in_file)).sum()),
                             "no_published_cell": int((linked["ccn"].isin(in_file) & ~has_pub).sum()),
                             "below_coverage": int(low.sum()),
                             "below_coverage_connecticut": int((low & (linked["state"] == "CT")).sum())}
    r_po = A.simulate(sub, g_po, "pay")
    r_co = A.simulate(sub, g_co, "pay")
    out["design_patient_origin"] = design_summary("Patient-origin SVI fifths", r_po, q_same, df["peer_group"])
    out["design_hospital_county_same_hospitals"] = design_summary("Hospital-county SVI fifths, same hospitals", r_co, q_same, df["peer_group"])
    by_po = group_table(r_po)
    by_po.to_csv(TAB / "patient_origin_by_fifth.csv")
    out["by_patient_origin_fifth"] = clean(by_po)
    out["delta_corr_between_designs"] = float(np.corrcoef(r_po["delta_pp"], r_co.loc[r_po.index, "delta_pp"])[0, 1])
    out["trend_patient_origin"] = A.trend(r_po, sub.loc[r_po.index, "svi_po"].to_numpy(float),
                                          sub.loc[r_po.index, "county_fips"].to_numpy())

    # suppressed cells: bounds allowed by CMS's 1-to-10 suppression rule
    hsaf, zc, svi = D.load_hsaf(), D.load_zcta_county(), D.load_svi_county()
    sens = {}
    for val in (1, 5, 10):
        po = D.patient_origin_index(hsaf, zc, svi, suppressed_as=val).set_index("ccn")
        alt = df[["ccn"]].join(po, on="ccn")
        f = df.copy()
        f["svi_po_alt"] = alt["po_index"].where(alt["po_mapped_share"] >= PO_MIN_SHARE)
        both = f["svi_po_alt"].notna() & ok
        r = A.simulate(f[f["svi_po_alt"].notna() & f["svi_overall"].notna()],
                       A.groups_quantile(f[f["svi_po_alt"].notna() & f["svi_overall"].notna()], "svi_po_alt"), "pay")
        sens[str(val)] = {"n_with_index": int((f["svi_po_alt"].notna() & f["svi_overall"].notna()).sum()),
                          "pearson_with_published_only": float(np.corrcoef(f.loc[both, "svi_po_alt"], f.loc[both, "svi_po"])[0, 1]),
                          **{k: v for k, v in design_summary(f"suppressed={val}", r, svi_q, df["peer_group"]).items()
                             if k in ("n", "gross_share", "q5_mean_delta_pp", "q5_net_share_own", "q1_mean_delta_pp",
                                      "pg5_net_share_own", "status_changed")}}
    out["suppression_sensitivity"] = sens
    return out


# ----------------------------------------------------------------------------
# 5. association models
# ----------------------------------------------------------------------------
def association_models(df: pd.DataFrame) -> dict:
    out = {}
    d = df[df["svi_overall"].notna() & df["mean_err"].notna()].copy()
    d["log_cases"] = np.log(d["total_cases"].clip(lower=1))
    specs = {"SVI only": ["svi_overall"],
             "Dual proportion only": ["dual_proportion"],
             "SVI and dual proportion": ["svi_overall", "dual_proportion"],
             "Plus ownership, region and volume": ["svi_overall", "dual_proportion", "ownership_cat", "region", "log_cases"]}
    d = d[d["region"].notna()]
    t = A.nested_models(d, "mean_err", specs)
    t["cv_r2"] = [A.cv_r2(d, "mean_err", terms) for terms in specs.values()]
    t.to_csv(TAB / "association_models.csv", index=False)
    out["n"] = int(len(d))
    out["n_in_cohort"] = int((d["pay"].notna() & (d["pay"] > 0)).sum())
    out["n_counties"] = int(d["county_fips"].nunique())
    out["models"] = clean(t)
    out["outcome"] = {"mean": float(d["mean_err"].mean()), "sd": float(d["mean_err"].std()),
                      "p10": float(d["mean_err"].quantile(0.1)), "p90": float(d["mean_err"].quantile(0.9))}
    out["predictor_sd"] = {"svi_overall": float(d["svi_overall"].std()), "dual_proportion": float(d["dual_proportion"].std())}
    out["predictor_iqr"] = {c: float(d[c].quantile(0.75) - d[c].quantile(0.25)) for c in ("svi_overall", "dual_proportion")}
    out["dual_p25_p75"] = [float(d["dual_proportion"].quantile(0.25)), float(d["dual_proportion"].quantile(0.75))]

    # sensitivity: outcome averaged over every reported ERR; unweighted mean; patient-origin index
    N, E, M, Dr, EL = H.matrices(df)
    f = df.copy()
    f["mean_err_all_reported"] = D.facility_err(E, N, np.isfinite(E), weighted=True)
    alt = {}
    for label, outcome, idx in [("all_reported_errs", "mean_err_all_reported", "svi_overall"),
                                ("unweighted_mean", "mean_err_unweighted", "svi_overall"),
                                ("patient_origin_index", "mean_err", "svi_po")]:
        x = f[f[idx].notna() & f[outcome].notna() & f["region"].notna()].copy()
        if idx == "svi_po":
            x = x[x["po_mapped_share"] >= PO_MIN_SHARE]
            x["svi_overall"] = x["svi_po"]
        x["log_cases"] = np.log(x["total_cases"].clip(lower=1))
        tt = A.nested_models(x, outcome, specs)
        tt["cv_r2"] = [A.cv_r2(x, outcome, terms) for terms in specs.values()]
        alt[label] = {"n": int(len(x)), "models": clean(tt)}
    out["sensitivity"] = alt
    return out


# ----------------------------------------------------------------------------
# main
# ----------------------------------------------------------------------------
def run(reps: int) -> dict:
    TAB.mkdir(parents=True, exist_ok=True)
    R = {"settings": {"bootstrap_reps": reps, "seed": A.SEED, "po_min_share": PO_MIN_SHARE,
                      "min_eligible_discharges": H.MIN_ELIGIBLE, "penalty_cap": H.PENALTY_CAP}}

    df = D.build()
    R["validation_fy2026"] = validate(df)
    R["cohort_fy2026"] = cohort_tables(df)
    main, res, svi_q = main_design(df, reps)
    df["svi_q"] = svi_q
    R["main_fy2026"] = main
    ch = characteristics(df, res)
    ch.to_csv(TAB / "characteristics_by_svi_fifth.csv")
    R["characteristics_by_svi_fifth"] = clean(ch)
    designs = alternative_designs(df, svi_q, res)
    R["designs"] = clean(designs)
    by_name = designs.set_index("design")
    R["bootstrap_supplement"] = A.county_bootstrap(df, A.groups_dual_by_index_half, "pay", reps=reps, return_draws=True)
    R["bootstrap_composite"] = A.county_bootstrap(df, A.groups_composite, "pay", reps=reps)
    # patient-origin design: every hospital stays in the frame so that the current design is rebuilt from all of
    # them; hospitals outside the patient-origin analysis simply have no patient-origin group
    po_frame = df.copy()
    po_ok = po_frame["svi_po"].notna() & (po_frame["po_mapped_share"] >= PO_MIN_SHARE) & po_frame["svi_overall"].notna()
    po_frame.loc[~po_ok, "svi_po"] = np.nan
    R["bootstrap_patient_origin"] = A.county_bootstrap(po_frame, lambda f: A.groups_quantile(f, "svi_po"), "pay", reps=reps,
                                                       return_draws=True)
    # county SVI fifths formed among the same hospitals, on the same resamples, for a paired comparison
    b_same = A.county_bootstrap(
        po_frame, lambda f: A.groups_quantile(f.assign(x=f["svi_overall"].where(f["svi_po"].notna())), "x"), "pay", reps=reps,
        return_draws=True)
    top, top_dual = ("by_index_fifth", 5, "net_share_own"), ("by_dual_group", 5, "net_share_own")
    R["paired_differences"] = {
        "supplement_minus_replacement_top_fifth": paired_difference(R["bootstrap_supplement"], main["bootstrap"], top),
        "supplement_minus_replacement_top_dual": paired_difference(R["bootstrap_supplement"], main["bootstrap"], top_dual),
        "patient_origin_minus_county_same_hospitals_top_fifth": paired_difference(R["bootstrap_patient_origin"], b_same, top)}
    R["patient_origin"] = patient_origin(df, svi_q)
    R["bootstrap_estimate_gap"] = {
        "replacement": main["bootstrap_estimate_gap"],
        "supplement": bootstrap_gap(R["bootstrap_supplement"],
                                    by_name.loc["Supplement: dual fifths split at SVI median (10 groups)"].to_dict() | {"design": "supplement"}),
        "composite": bootstrap_gap(R["bootstrap_composite"],
                                   by_name.loc["Composite of dual and SVI percentile ranks (5 groups)"].to_dict() | {"design": "composite"}),
        "patient_origin": bootstrap_gap(R["bootstrap_patient_origin"], R["patient_origin"]["design_patient_origin"]),
        "county_svi_same_hospitals": bootstrap_gap(b_same, R["patient_origin"]["design_hospital_county_same_hospitals"])}
    for b in (main["bootstrap"], R["bootstrap_supplement"], R["bootstrap_patient_origin"]):
        b.pop("_draws", None)
    # patient-origin index built from ZIP-level (ZCTA) SVI ranks, which varies within a county
    if df["svi_po_zip"].notna().any():
        z_ok = df["svi_po_zip"].notna() & (df["po_zip_mapped_share"] >= PO_MIN_SHARE) & df["svi_overall"].notna()
        zf = df.copy()
        zf.loc[~z_ok, "svi_po_zip"] = np.nan
        sub = df[z_ok]
        r_z = A.simulate(sub, A.groups_quantile(sub, "svi_po_zip"), "pay")
        z_sum = design_summary("ZIP-level patient-origin SVI fifths", r_z, svi_q, df["peer_group"])
        multi = sub.groupby("county_fips")["ccn"].transform("size") > 1
        within = sub[multi].groupby("county_fips")
        R["patient_origin_zip"] = {
            "n_meeting_coverage": int(z_ok.sum()), "n_cohort": int((z_ok & df["pay"].notna()).sum()),
            "n_connecticut": int((z_ok & (df["state"] == "CT")).sum()),
            "pearson_with_county_svi": float(sub[["svi_po_zip", "svi_overall"]].corr().iloc[0, 1]),
            "pearson_with_county_patient_origin": float(sub[["svi_po_zip", "svi_po"]].dropna().corr().iloc[0, 1]),
            "same_fifth_as_county_svi": float((A.groups_quantile(sub, "svi_po_zip") == A.groups_quantile(sub, "svi_overall")).mean()),
            "within_county_sd_median": float(within["svi_po_zip"].std().median()),
            "within_county_range_median": float((within["svi_po_zip"].max() - within["svi_po_zip"].min()).median()),
            "n_multi_hospital_counties": int(within.ngroups),
            "design": z_sum,
            "bootstrap": A.county_bootstrap(zf, lambda f: A.groups_quantile(f, "svi_po_zip"), "pay", reps=reps)}
        R["bootstrap_estimate_gap"]["patient_origin_zip"] = bootstrap_gap(R["patient_origin_zip"]["bootstrap"], z_sum)
    # why resampled values are shifted: two diagnostic schemes for the replacement design
    diag = {}
    for scheme in ("fixed_medians", "half_sample"):
        bd = A.county_bootstrap(df, lambda f: A.groups_quantile(f, "svi_overall"), "pay", reps=max(200, reps // 4), scheme=scheme)
        diag[scheme] = {"reps": bd["reps"],
                        "gross_share_median": bd["resample_median"]["gross_share"], "gross_share_sd": bd["se"]["gross_share"],
                        "top_fifth_net_share_own_median": bd["resample_median"]["by_index_fifth"][5]["net_share_own"],
                        "top_fifth_net_share_own_sd": bd["se"]["by_index_fifth"][5]["net_share_own"],
                        "top_dual_net_share_own_median": bd["resample_median"]["by_dual_group"][5]["net_share_own"]}
    R["bootstrap_diagnostics"] = diag
    R["association"] = association_models(df)

    if FY2025.exists():
        d25 = D.build(FY2025)
        R["validation_fy2025"] = validate(d25)
        R["cohort_fy2025"] = {"n_all": int(len(d25)), "n_svi": int(d25["svi_overall"].notna().sum()),
                              "n_cohort": int((d25["svi_overall"].notna() & d25["pay"].notna()).sum()),
                              "link_method": clean(d25["link_method"].fillna("unlinked").value_counts())}
        main25, res25, q25 = main_design(d25, reps, tag="_fy2025")
        R["main_fy2025"] = main25
        R["bootstrap_estimate_gap"]["replacement_fy2025"] = main25["bootstrap_estimate_gap"]
        main25["bootstrap"].pop("_draws", None)
        # the supplement design in the second year
        r_sup25 = A.simulate(d25, A.groups_dual_by_index_half(d25), "pay")
        sup25 = design_summary("Supplement, FY 2025", r_sup25, q25, d25["peer_group"])
        R["supplement_fy2025"] = {"summary": sup25,
                                  "by_svi_fifth": clean(group_table(r_sup25, q25.reindex(r_sup25.index))),
                                  "bootstrap": A.county_bootstrap(d25, A.groups_dual_by_index_half, "pay", reps=reps)}
        R["bootstrap_estimate_gap"]["supplement_fy2025"] = bootstrap_gap(R["supplement_fy2025"]["bootstrap"], sup25)
        both = set(df.loc[res.index, "ccn"]) & set(d25.loc[res25.index, "ccn"])
        a = res.assign(ccn=df.loc[res.index, "ccn"]).set_index("ccn").loc[sorted(both), "delta_pp"]
        b = res25.assign(ccn=d25.loc[res25.index, "ccn"]).set_index("ccn").loc[sorted(both), "delta_pp"]
        R["fy_agreement"] = {"n_hospitals_in_both": len(both), "pearson_delta_pp": float(np.corrcoef(a, b)[0, 1]),
                             "same_sign_share": float((np.sign(a.round(6)) == np.sign(b.round(6))).mean())}

    R = clean(R)                     # plain JSON types, so the returned object equals what is read back from disk
    (OUT / "results.json").write_text(json.dumps(R, indent=1), encoding="utf-8")
    return R


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="200 bootstrap resamples instead of 2,000")
    a = ap.parse_args()
    R = run(200 if a.quick else A.BOOT_REPS)
    v = R["validation_fy2026"]
    print(f"FY 2026: payment adjustment factor reproduced for {v['paf_reproduced']} of {v['n_hospitals']} hospitals")
    s = R["main_fy2026"]["summary"]
    print(f"Main design: n={s['n']}, gross reallocation {s['gross_share']:.2%} of penalties, "
          f"status changed for {s['status_changed']:.2%}")
