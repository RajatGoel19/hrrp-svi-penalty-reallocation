"""
Counterfactual peer-grouping designs, summaries, and uncertainty for the HRRP
simulation. Uses hrrp_sim for the formula and hrrp_data for the hospital table.
"""
from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
import pandas as pd

import hrrp_sim as H

N_GROUPS = 5
BOOT_REPS = 2000
SEED = 42
NORMAL = NormalDist()
BIAS_CORRECTED = ("gross_share", "net_share", "status_changed")     # quantities that resampling noise can only raise
Z95 = NORMAL.inv_cdf(0.975)


# ----------------------------------------------------------------------------
# designs
# ----------------------------------------------------------------------------
def simulate(df: pd.DataFrame, groups, weight_col: str = "pay", neutral: bool = True) -> pd.DataFrame:
    """Apply an alternative peer grouping and return per-hospital results.

    `groups`: integer array aligned to df (values < 0 = hospital has no group).
    Baseline = CMS's actual FY reduction (published medians, published neutrality
    modifier), which the code reproduces exactly. Counterfactual = same formula
    with medians taken within `groups`. With neutral=True the neutrality modifier
    is re-solved so that weighted total reductions equal the baseline total among
    hospitals that have both a group and a weight; with neutral=False CMS's
    published modifier is kept and the total is allowed to move.
    """
    N, E, M, D, EL = H.matrices(df)
    nu = df["neutrality"].to_numpy(float)
    g = np.asarray(groups).astype(int)
    w = df[weight_col].to_numpy(float)
    cohort = (g >= 0) & np.isfinite(w) & (w > 0)

    red_obs = H.reduction(nu, H.excess(E, D, M, EL))
    med = H.group_medians(E, g)                       # all hospitals in the group, as CMS does
    exc = H.excess(E, D, med, EL)
    if neutral:
        m = H.solve_neutrality(exc[cohort], w[cohort], float((w[cohort] * red_obs[cohort]).sum()))
    else:
        m = float(np.nanmedian(nu))
    red_cf = H.reduction(m, exc)

    out = df.loc[cohort, ["ccn"]].copy()
    out["group"] = g[cohort]
    out["weight"] = w[cohort]
    out["red_obs"] = red_obs[cohort]
    out["red_cf"] = red_cf[cohort]
    out["delta_pp"] = (out["red_cf"] - out["red_obs"]) * 100.0
    out["delta_usd"] = out["weight"] * (out["red_cf"] - out["red_obs"])
    out["pen_obs"] = H.is_penalized(out["red_obs"].to_numpy())
    out["pen_cf"] = H.is_penalized(out["red_cf"].to_numpy())
    paf_obs = np.round(1 - out["red_obs"].to_numpy(), H.PAF_DECIMALS)
    paf_cf = np.round(1 - out["red_cf"].to_numpy(), H.PAF_DECIMALS)
    out["direction"] = np.where(paf_cf < paf_obs, "higher", np.where(paf_cf > paf_obs, "lower", "same"))
    out.attrs["neutrality"] = m
    out.attrs["n_grouped"] = int((g >= 0).sum())
    return out


def totals(res: pd.DataFrame, by=None) -> dict:
    """Headline quantities for a simulate() result.

    gross = half the sum of absolute hospital-level dollar changes: the dollars
            that move between hospitals.
    net   = sum of the positive net dollar changes across groups `by` (default:
            the design's own groups): the dollars that move between groups.
    """
    by = res["group"] if by is None else by
    total = float((res["weight"] * res["red_obs"]).sum())
    total_cf = float((res["weight"] * res["red_cf"]).sum())
    gross = float(res["delta_usd"].abs().sum() / 2.0)
    net_by = res.groupby(np.asarray(by))["delta_usd"].sum()
    return {
        "n": len(res),
        "neutrality": res.attrs.get("neutrality"),
        "total_obs": total,
        "total_cf": total_cf,
        "gross": gross,
        "gross_share": gross / total,
        "net_between": float(net_by[net_by > 0].sum()),
        "net_share": float(net_by[net_by > 0].sum()) / total,
        "pen_obs": float(res["pen_obs"].mean()),
        "pen_cf": float(res["pen_cf"].mean()),
        "status_changed": float((res["pen_obs"] != res["pen_cf"]).mean()),
        "newly_penalized": int((~res["pen_obs"] & res["pen_cf"]).sum()),
        "no_longer_penalized": int((res["pen_obs"] & ~res["pen_cf"]).sum()),
    }


def by_group(res: pd.DataFrame, by=None) -> pd.DataFrame:
    by = res["group"] if by is None else pd.Series(np.asarray(by), index=res.index)
    g = res.groupby(by)
    out = pd.DataFrame({
        "n": g.size(),
        "red_obs_pp": g["red_obs"].mean() * 100,
        "red_cf_pp": g["red_cf"].mean() * 100,
        "delta_pp": g["delta_pp"].mean(),
        "pct_higher": g["direction"].apply(lambda s: (s == "higher").mean() * 100),
        "pct_lower": g["direction"].apply(lambda s: (s == "lower").mean() * 100),
        "pct_same": g["direction"].apply(lambda s: (s == "same").mean() * 100),
        "pen_obs_pct": g["pen_obs"].mean() * 100,
        "pen_cf_pct": g["pen_cf"].mean() * 100,
        "net_usd_m": g["delta_usd"].sum() / 1e6,
    })
    return out


# ----------------------------------------------------------------------------
# peer-group definitions
# ----------------------------------------------------------------------------
def groups_quantile(df: pd.DataFrame, col: str, n: int = N_GROUPS):
    """Equal-count groups of hospitals by `col` (ties share a group)."""
    return H.quantile_groups(df[col].to_numpy(float), n)


def groups_fixed_fifths(df: pd.DataFrame, col: str = "svi_overall"):
    """Groups cut at fixed index values 0.2, 0.4, 0.6, 0.8 (national county fifths for SVI)."""
    v = df[col].to_numpy(float)
    g = np.where(np.isfinite(v), np.minimum(np.floor(np.nan_to_num(v) * 5).astype(int) + 1, 5), -1)
    return g


def groups_dual_by_index_half(df: pd.DataFrame, col: str = "svi_overall"):
    """Ten groups: each CMS dual-proportion peer group split at its own median of `col`."""
    pg = df["peer_group"].to_numpy(float)
    v = df[col].to_numpy(float)
    g = np.full(len(df), -1, dtype=int)
    for k in range(1, 6):
        rows = (pg == k) & np.isfinite(v)
        if rows.any():
            med = np.median(v[rows])
            g[rows] = (k - 1) * 2 + (v[rows] > med).astype(int) + 1
    return g


def groups_composite(df: pd.DataFrame, cols=("dual_proportion", "svi_overall"), n: int = N_GROUPS):
    """Quantile groups of the mean percentile rank of `cols` among hospitals that have all of them."""
    ok = df[list(cols)].notna().all(axis=1)
    score = pd.Series(np.nan, index=df.index)
    score[ok] = sum(df.loc[ok, c].rank(pct=True) for c in cols) / len(cols)
    return H.quantile_groups(score.to_numpy(float), n)


# ----------------------------------------------------------------------------
# inference
# ----------------------------------------------------------------------------
def _ncdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def ols_cluster(y, X, clusters):
    """OLS with cluster-robust (CR1) standard errors. Returns beta, se, p, r2."""
    y = np.asarray(y, float)
    X = np.asarray(X, float)
    XtXi = np.linalg.pinv(X.T @ X)
    beta = XtXi @ (X.T @ y)
    resid = y - X @ beta
    n, k = X.shape
    meat = np.zeros((k, k))
    codes = pd.factorize(np.asarray(clusters))[0]
    for gidx in np.unique(codes):
        rows = codes == gidx
        s = X[rows].T @ resid[rows]
        meat += np.outer(s, s)
    G = len(np.unique(codes))
    V = (G / (G - 1)) * ((n - 1) / (n - k)) * XtXi @ meat @ XtXi
    se = np.sqrt(np.diag(V))
    p = np.array([2 * (1 - _ncdf(abs(b / s))) if s > 0 else np.nan for b, s in zip(beta, se)])
    r2 = 1 - float(resid @ resid) / float(((y - y.mean()) ** 2).sum())
    return beta, se, p, r2


def trend(res: pd.DataFrame, x, clusters) -> dict:
    """Slope of delta_pp on a continuous index (0-1), county-clustered."""
    x = np.asarray(x, float)
    X = np.column_stack([np.ones(len(x)), x])
    b, se, p, r2 = ols_cluster(res["delta_pp"].to_numpy(float), X, clusters)
    return {"slope": b[1], "lo": b[1] - 1.96 * se[1], "hi": b[1] + 1.96 * se[1], "p": p[1]}


def county_bootstrap(df: pd.DataFrame, group_fn, weight_col: str = "pay", reps: int = BOOT_REPS,
                     seed: int = SEED, cluster_col: str = "county_fips", index_col: str = "svi_overall",
                     scheme: str = "bootstrap", return_draws: bool = False) -> dict:
    """County-level bootstrap of a peer-grouping design, with both arms recomputed in every resample.

    Counties (with all their hospitals) are resampled with replacement; a hospital
    with no county is its own cluster, so that every hospital CMS uses for the
    current peer groups can be drawn. In each resample the current design is
    rebuilt the way CMS builds it (fifths of the resampled hospitals by dual
    proportion, their medians, the published neutrality modifier), and the
    alternative design is built from `group_fn(frame)` (frame carries the
    resample's own peer groups in `peer_group`), with its neutrality modifier
    solved so that total penalty dollars equal the resample's total under the
    current design. The change for each hospital is the difference between the
    two arms. Applied to the unresampled data, the same steps return the published
    reductions and the point estimates reported elsewhere (`estimate`).

    Results are summarised by fifth of `index_col` and by dual-share peer group,
    both re-formed in the resample.

    Intervals. Group medians re-estimated in a resample are noisier than the
    full-data medians, and the two arms take their medians from different groups
    of hospitals, so the added noise does not cancel in the difference and the
    resampled values are not centred on the estimates (`resample_median`). For
    changes in groups of hospitals the reported 95% interval is the estimate plus
    or minus 1.96 standard deviations of the resampled values (`se`). For the
    quantities that noise can only push upward (dollars moved between hospitals
    or groups, and hospitals changing penalty status; see `BIAS_CORRECTED`) the
    reported interval is the bias-corrected percentile interval. Every form
    (normal, percentile, basic, bias-corrected) is returned as well. The hospitals are
    nearly the full population in the program, so an interval shows how much an
    estimate depends on which counties are present.

    `scheme` chooses what is drawn. "bootstrap" is the analysis described above.
    Two diagnostics show where the shift comes from: "fixed_medians" resamples
    counties but keeps the groups and medians of both arms at their full-data
    values, and "half_sample" draws half of the counties without replacement, so
    that no hospital appears twice, and rebuilds everything.
    """
    if scheme not in ("bootstrap", "fixed_medians", "half_sample"):
        raise ValueError(f"unknown scheme: {scheme}")
    use = df.reset_index(drop=True)
    N, E, M, D, EL = H.matrices(use)
    nu = use["neutrality"].to_numpy(float)
    w = use[weight_col].to_numpy(float)
    has_w = np.isfinite(w) & (w > 0)
    idx_val = use[index_col].to_numpy(float)
    dual = use["dual_proportion"].to_numpy(float)
    cluster = use[cluster_col].astype(object).where(use[cluster_col].notna(), "hospital " + use["ccn"].astype(str))
    codes, uniq = pd.factorize(cluster)
    members = [np.flatnonzero(codes == c) for c in range(len(uniq))]
    slim = use[[c for c in ("svi_overall", "svi_po", "svi_po_zip", "dual_proportion", "peer_group", "svi_t1", "svi_t2",
                            "svi_t3", "svi_t4", "adi_county") if c in use.columns]]
    metrics = ("mean_delta_pp", "net_share_own", "net_share_total", "pct_higher", "pct_lower")

    def build(rows):
        """Groups and medians of both arms, and the reporting fifths, formed from `rows`."""
        pg = H.quantile_groups(dual[rows], 5)                     # current design, rebuilt from these rows
        frame = slim.iloc[rows].reset_index(drop=True)
        frame["peer_group"] = pg
        g = np.asarray(group_fn(frame)).astype(int)
        return pg, g, H.quantile_groups(idx_val[rows], 5), H.group_medians(E[rows], pg), H.group_medians(E[rows], g)

    everything = np.arange(len(use))
    full = build(everything)

    def one(rows) -> dict:
        """Both arms and every summary for one set of hospital rows."""
        pg, g, fifth, med_cur, med_alt = [x[rows] for x in full] if scheme == "fixed_medians" else build(rows)
        ro = H.reduction(nu[rows], H.excess(E[rows], D[rows], med_cur, EL[rows]))
        exc = H.excess(E[rows], D[rows], med_alt, EL[rows])
        hw = has_w[rows] & (g >= 0) & (pg >= 0)
        wr = w[rows]
        tot = float((wr[hw] * ro[hw]).sum())
        m = H.solve_neutrality(exc[hw], wr[hw], tot)
        rc = H.reduction(m, exc)
        d = rc - ro
        po, pc = np.round(1 - ro, H.PAF_DECIMALS), np.round(1 - rc, H.PAF_DECIMALS)
        s = {}
        for lab, key in (("by_index_fifth", fifth), ("by_dual_group", pg)):
            for k in range(1, 6):
                sel = hw & (key == k)
                if not sel.any():
                    s.update({(lab, k, name): np.nan for name in metrics})
                    continue
                dusd = float((wr[sel] * d[sel]).sum())
                s[(lab, k, "mean_delta_pp")] = float(d[sel].mean() * 100)
                s[(lab, k, "net_share_own")] = dusd / float((wr[sel] * ro[sel]).sum())
                s[(lab, k, "net_share_total")] = dusd / tot
                s[(lab, k, "pct_higher")] = float((pc[sel] < po[sel]).mean() * 100)
                s[(lab, k, "pct_lower")] = float((pc[sel] > po[sel]).mean() * 100)
        dusd_all = wr[hw] * d[hw]
        s[("gross_share",)] = float(np.abs(dusd_all).sum() / 2 / tot)
        gnet = pd.Series(dusd_all).groupby(g[hw]).sum()
        s[("net_share",)] = float(gnet[gnet > 0].sum() / tot)
        s[("slope",)] = float(np.polyfit(idx_val[rows][hw], d[hw] * 100, 1)[0])
        s[("status_changed",)] = float(((po[hw] < 1) != (pc[hw] < 1)).mean())
        s[("top_minus_bottom_fifth_pp",)] = s[("by_index_fifth", 5, "mean_delta_pp")] - s[("by_index_fifth", 1, "mean_delta_pp")]
        return s

    est = one(everything)
    rng = np.random.default_rng(seed)
    draws = {key: np.empty(reps) for key in est}
    for i in range(reps):
        if scheme == "half_sample":
            pick = rng.permutation(len(uniq))[: len(uniq) // 2]
        else:
            pick = rng.integers(0, len(uniq), len(uniq))
        for key, v in one(np.concatenate([members[c] for c in pick])).items():
            draws[key][i] = v

    def nest(fn) -> dict:
        o = {lab: {k: {} for k in range(1, 6)} for lab in ("by_index_fifth", "by_dual_group")}
        for key in est:
            if len(key) == 1:
                o[key[0]] = fn(key)
            else:
                o[key[0]][key[1]][key[2]] = fn(key)
        return o

    def bias_corrected(key):
        v = draws[key][np.isfinite(draws[key])]
        share = min(max(float((v < est[key]).mean()), 1 / (len(v) + 1)), len(v) / (len(v) + 1))
        z0 = NORMAL.inv_cdf(share)
        return tuple(float(np.percentile(v, 100 * NORMAL.cdf(2 * z0 + z))) for z in (-Z95, Z95))

    sd = {key: float(np.nanstd(v, ddof=1)) for key, v in draws.items()}
    lo = {key: float(np.nanpercentile(v, 2.5)) for key, v in draws.items()}
    hi = {key: float(np.nanpercentile(v, 97.5)) for key, v in draws.items()}
    med = {key: float(np.nanmedian(v)) for key, v in draws.items()}
    normal = lambda key: (est[key] - Z95 * sd[key], est[key] + Z95 * sd[key])
    out = nest(lambda key: bias_corrected(key) if key[0] in BIAS_CORRECTED else normal(key))
    if return_draws:
        out["_draws"] = draws                 # in memory only: lets the caller pair two designs on the same resamples
    out.update({
        "normal": nest(normal),
        "estimate": nest(lambda key: est[key]),
        "se": nest(lambda key: sd[key]),
        "resample_median": nest(lambda key: med[key]),
        "percentile": nest(lambda key: (lo[key], hi[key])),
        "basic": nest(lambda key: (2 * est[key] - hi[key], 2 * est[key] - lo[key])),
        "bias_corrected": nest(bias_corrected),
        "bootstrap_median": {"gross_share": med[("gross_share",)], "status_changed": med[("status_changed",)],
                             "top_fifth_mean_delta_pp": med[("by_index_fifth", 5, "mean_delta_pp")],
                             "bottom_fifth_mean_delta_pp": med[("by_index_fifth", 1, "mean_delta_pp")],
                             "top_fifth_net_share_own": med[("by_index_fifth", 5, "net_share_own")],
                             "top_dual_net_share_own": med[("by_dual_group", 5, "net_share_own")]},
        "interval": "estimate +/- 1.96 standard deviations of the resampled values; bias-corrected percentile for "
                    + ", ".join(BIAS_CORRECTED),
        "scheme": scheme, "reps": reps, "n_clusters": int(len(uniq))})
    return out


# ----------------------------------------------------------------------------
# association models
# ----------------------------------------------------------------------------
def design_matrix(d: pd.DataFrame, terms) -> pd.DataFrame:
    cols = [pd.Series(1.0, index=d.index, name="const")]
    for t in terms:
        if t in ("ownership_cat", "region"):
            cols.append(pd.get_dummies(d[t], prefix=t, drop_first=True).astype(float))
        else:
            cols.append(d[t].astype(float))
    return pd.concat(cols, axis=1)


def nested_models(d: pd.DataFrame, outcome: str, specs: dict, cluster_col: str = "county_fips") -> pd.DataFrame:
    rows = []
    for name, terms in specs.items():
        X = design_matrix(d, terms)
        b, se, p, r2 = ols_cluster(d[outcome], X.to_numpy(), d[cluster_col])
        row = {"model": name, "n": len(d), "r2": r2}
        for v in ("svi_overall", "dual_proportion"):
            if v in X.columns:
                i = list(X.columns).index(v)
                row.update({v + "_b": b[i], v + "_lo": b[i] - 1.96 * se[i], v + "_hi": b[i] + 1.96 * se[i], v + "_p": p[i]})
        rows.append(row)
    return pd.DataFrame(rows)


def cv_r2(d: pd.DataFrame, outcome: str, terms, group_col: str = "county_fips", k: int = 10, seed: int = SEED) -> float:
    """Out-of-sample R-squared from k-fold cross-validation with whole counties held out."""
    X = design_matrix(d, terms).to_numpy(float)
    y = d[outcome].to_numpy(float)
    codes, uniq = pd.factorize(d[group_col])
    rng = np.random.default_rng(seed)
    fold_of = rng.permutation(len(uniq)) % k
    fold = fold_of[codes]
    sse = sst = 0.0
    for f in range(k):
        tr, te = fold != f, fold == f
        beta = np.linalg.pinv(X[tr].T @ X[tr]) @ (X[tr].T @ y[tr])
        sse += float(((y[te] - X[te] @ beta) ** 2).sum())
        sst += float(((y[te] - y[tr].mean()) ** 2).sum())
    return 1 - sse / sst
