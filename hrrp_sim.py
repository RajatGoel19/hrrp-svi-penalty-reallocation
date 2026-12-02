"""
Core arithmetic for the Hospital Readmissions Reduction Program (HRRP) payment
adjustment, shared by the notebook and the analysis scripts.

CMS formula (42 CFR 412.154), per hospital h:

    reduction_h = min(0.03, NM * sum_c [ r_hc * max(0, ERR_hc - median_gc) ])
    payment adjustment factor_h = 1 - reduction_h

where c runs over the six measures, r_hc is the DRG payment ratio, median_gc is
the median ERR of the hospital's peer group g, and NM is the neutrality
modifier. Two rules matter and they are different:

  1. Eligibility. A measure contributes to a hospital's own reduction only if
     the hospital has at least 25 eligible discharges for it (CMS FY 2026 HRRP
     supplemental file, variable description: "Measures with fewer than 25
     eligible discharges are not eligible to contribute to the payment
     reduction calculation").
  2. Medians. The peer-group median ERR is taken over every hospital in the
     peer group with a reported ERR for the measure, including hospitals with
     fewer than 25 eligible discharges. This is not stated in the variable
     description; it is the rule that reproduces all 30 published FY 2026
     medians exactly (restricting to hospitals with 25 or more reproduces none).

With both rules, the published FY 2026 payment adjustment factor is reproduced
for every hospital to the published 4-decimal rounding.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

CONDITIONS = ["AMI", "COPD", "HF", "pneumonia", "CABG", "THA/TKA"]
TAGS = ["ami", "copd", "hf", "pneumonia", "cabg", "thatka"]
PENALTY_CAP = 0.03
MIN_ELIGIBLE = 25          # CMS minimum eligible discharges for a measure to count
PAF_DECIMALS = 4           # CMS publishes the payment adjustment factor to 4 decimals


def _find_col(cols, *tokens):
    for c in cols:
        cl = str(c).lower()
        if all(t.lower() in cl for t in tokens):
            return c
    return None


def load_supplemental(path) -> pd.DataFrame:
    """Read a CMS HRRP supplemental data file (IPPS final rule) into tidy columns.

    Returns one row per hospital with: ccn, paf, dual_proportion, peer_group,
    neutrality, and for each measure tag: n_<tag> (eligible discharges),
    err_<tag>, med_<tag> (published peer-group median), drg_<tag> (DRG payment
    ratio), pen_<tag> (published penalty indicator, True/False/NaN).
    """
    xl = pd.ExcelFile(path)
    sheet = None
    for s in xl.sheet_names:
        probe = pd.read_excel(xl, sheet_name=s, header=1, nrows=1)
        if _find_col(probe.columns, "payment adjustment factor") and _find_col(probe.columns, "ccn"):
            sheet = s
            break
    if sheet is None:
        raise ValueError(f"No HRRP data sheet found in {path}")
    df = pd.read_excel(xl, sheet_name=sheet, header=1)
    df.columns = [str(c).strip() for c in df.columns]
    cols = df.columns
    num = lambda s: pd.to_numeric(s, errors="coerce")

    out = pd.DataFrame()
    out["ccn"] = (df[_find_col(cols, "hospital ccn")].astype(str)
                  .str.replace(r"\.0$", "", regex=True).str.strip().str.zfill(6))
    out["paf"] = num(df[_find_col(cols, "payment adjustment factor")])
    out["dual_proportion"] = num(df[_find_col(cols, "dual proportion")])
    out["peer_group"] = num(df[_find_col(cols, "peer group assignment")])
    out["neutrality"] = num(df[_find_col(cols, "neutrality modifier")])
    for cond, tag in zip(CONDITIONS, TAGS):
        out["n_" + tag] = num(df[_find_col(cols, "eligible discharges for " + cond)])
        # "ERR for X" also matches "Peer group median ERR for X"; pick the exact one
        err_col = next(c for c in cols if c.lower() == ("err for " + cond).lower())
        out["err_" + tag] = num(df[err_col])
        out["med_" + tag] = num(df[_find_col(cols, "median ERR for " + cond)])
        out["drg_" + tag] = num(df[_find_col(cols, "DRG payment ratio for " + cond)])
        pen = df[_find_col(cols, "penalty indicator for " + cond)].astype(str).str.strip().str.upper()
        out["pen_" + tag] = pen.map({"Y": True, "N": False})
    out = out[out["ccn"].str.fullmatch(r"\d{6}")].reset_index(drop=True)
    out.attrs["sheet"] = sheet
    return out


def matrices(df: pd.DataFrame):
    """Return (N, E, M, D, ELIG) as arrays (hospitals x measures).

    E holds every reported ERR (used for peer-group medians). ELIG is True where
    the hospital has at least MIN_ELIGIBLE eligible discharges for the measure
    (used for the hospital's own excess).
    """
    N = df[["n_" + t for t in TAGS]].to_numpy(float)
    E = df[["err_" + t for t in TAGS]].to_numpy(float)
    M = df[["med_" + t for t in TAGS]].to_numpy(float)
    D = df[["drg_" + t for t in TAGS]].to_numpy(float)
    ELIG = N >= MIN_ELIGIBLE
    return N, E, M, D, ELIG


def excess(E, D, M, elig):
    """sum_c r_hc * max(0, ERR_hc - median_c) over the hospital's eligible measures."""
    ok = elig & np.isfinite(E) & np.isfinite(M) & np.isfinite(D)
    return np.where(ok, D * np.maximum(0.0, E - M), 0.0).sum(axis=1)


def reduction(neutrality, exc, cap=PENALTY_CAP):
    """Payment reduction as a proportion (0 to cap)."""
    return np.minimum(cap, neutrality * exc)


def is_penalized(red):
    """Penalized the way CMS publishes it: the 4-decimal factor is below 1.0000."""
    return np.round(1.0 - red, PAF_DECIMALS) < 1.0


def group_medians(E, groups):
    """Peer-group median ERR per measure, broadcast back to hospitals.

    `groups` is an integer array (hospitals,), with values < 0 meaning "no group".
    Medians use every reported ERR in the group, as CMS does (see module docstring).
    """
    groups = np.asarray(groups)
    out = np.full_like(E, np.nan, dtype=float)
    for g in np.unique(groups[groups >= 0]):
        rows = groups == g
        for j in range(E.shape[1]):
            v = E[rows, j]
            v = v[np.isfinite(v)]
            if v.size:
                out[rows, j] = np.median(v)
    return out


def solve_neutrality(exc, weights, target, cap=PENALTY_CAP, hi=50.0, iters=80):
    """Neutrality modifier m with sum(weights * min(cap, m * exc)) == target.

    This is CMS's budget-neutrality condition: the modifier equates total
    program savings under the candidate peer grouping to a fixed total.
    """
    lo = 0.0
    f = lambda m: float((weights * np.minimum(cap, m * exc)).sum())
    if f(hi) < target:
        raise ValueError("target savings unreachable under the cap")
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        if f(mid) < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def quantile_groups(values, n_groups):
    """Equal-count groups (1..n_groups) of hospitals by `values`; ties share a group.

    Hospitals in the same county have the same index value and therefore always
    land in the same group. NaN -> -1 (no group).

    Cut points are the usual interpolated quantiles. A value equal to a cut point
    goes to the lower group. Values and cut points are compared after rounding to
    10 decimals, because an interpolated cut point that should equal an observed
    value can come out a few units in the last place below it, which would
    otherwise send every hospital with that value to the upper group.
    """
    v = pd.Series(np.asarray(values, float))
    g = pd.Series(-1, index=v.index, dtype=int)
    ok = v.notna()
    x = v[ok].round(10)
    _, edges = pd.qcut(x, n_groups, retbins=True, duplicates="drop")
    if len(edges) - 1 != n_groups:
        raise ValueError(f"cannot form {n_groups} groups: one value holds more than 1/{n_groups} of the hospitals")
    g[ok] = np.searchsorted(np.round(edges[1:-1], 10), x.to_numpy(), side="left") + 1
    return g.to_numpy()


def counterfactual(E, D, elig, groups, weights, target, cap=PENALTY_CAP):
    """Reductions under an alternative peer grouping, total savings held at `target`.

    Returns (reduction array, neutrality modifier, group-median matrix).
    """
    med = group_medians(E, groups)
    exc = excess(E, D, med, elig)
    m = solve_neutrality(exc, weights, target, cap)
    return reduction(m, exc, cap), m, med
