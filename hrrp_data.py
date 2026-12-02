"""
Assemble the hospital-level analytic table from the bundled public files.

Every input is a public file under data/. Hospitals are linked across CMS files
by CMS Certification Number (CCN) and to a county (or county-equivalent) by:

  1. state + county name from CMS Hospital General Information, after
     normalising spelling (see county_key and COUNTY_ALIASES);
  2. for Connecticut, town -> 2022 planning region (the county-equivalents used
     by SVI 2022), from the Census Bureau's county-to-county-subdivision
     crosswalk for Connecticut (see CT_TOWN_FIPS);
  3. for hospitals absent from Hospital General Information, provider ZIP code
     (CMS Medicare Inpatient Hospitals by Provider) -> county holding the largest
     share of the ZIP Code Tabulation Area's land (Census 2020 ZCTA-county file).

A few General Information records name a county that the hospital's own ZIP
code does not touch. reconcile_counties() settles each such conflict with the
Hospital Service Area File: the hospital goes to whichever of the two counties
more of its Medicare inpatients live in.

A second, patient-origin index is built from the CMS Hospital Service Area File
(Medicare inpatient cases by hospital and beneficiary ZIP code): the case-weighted
mean county SVI of the ZIP codes a hospital's Medicare inpatients live in.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

import hrrp_sim as H

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
EXT = ROOT / "data" / "external"

SVI_MISSING = -999.0

REGION = {}
for _r, _s in {"Northeast": "CT ME MA NH RI VT NJ NY PA",
               "Midwest": "IL IN MI OH WI IA KS MN MO NE ND SD",
               "South": "DE FL GA MD NC SC VA DC WV AL KY MS TN AR LA OK TX",
               "West": "AZ CO ID MT NV NM UT WY AK CA HI OR WA"}.items():
    for _x in _s.split():
        REGION[_x] = _r

# Spelling variants in CMS Hospital General Information that normalisation alone
# does not resolve: (state, hospital-file key) -> SVI county key.
COUNTY_ALIASES = {
    ("DC", "THEDISTRICT"): "DISTRICTOFCOLUMBIA",
    ("LA", "EBATONROUGE"): "EASTBATONROUGE",
    ("LA", "JEFFRSONDAVIS"): "JEFFERSONDAVIS",
    ("NE", "SCOTTBLUFF"): "SCOTTSBLUFF",
}

# Connecticut places named in the hospital file that are villages inside a town.
CT_VILLAGE_TO_TOWN = {
    "STAFFORD SPRINGS": "STAFFORD",
    "WILLIMANTIC": "WINDHAM",
    "ROCKVILLE": "VERNON",
}

# Connecticut town -> 2022 planning-region FIPS, for every town that has a
# hospital in the HRRP files. Transcribed from the Census Bureau crosswalk
# "ct_cou_to_cousub_crosswalk.txt" (dated 2023-09-11) at
# https://www2.census.gov/geo/docs/reference/ct_change/ , columns
# COUSUB_NAMELSAD and NEW_COUNTYFP.
CT_TOWN_FIPS = {
    "BRIDGEPORT": "09120",
    "DANBURY": "09190", "GREENWICH": "09190", "NORWALK": "09190", "STAMFORD": "09190",
    "FARMINGTON": "09110", "HARTFORD": "09110", "MANCHESTER": "09110", "NEW BRITAIN": "09110",
    "STAFFORD": "09110", "VERNON": "09110",
    "BRISTOL": "09140", "DERBY": "09140", "WATERBURY": "09140",
    "SHARON": "09160", "TORRINGTON": "09160",
    "MIDDLETOWN": "09130",
    "MERIDEN": "09170", "NEW HAVEN": "09170",
    "NEW LONDON": "09180", "NORWICH": "09180", "WINDHAM": "09180",
    "PUTNAM": "09150",
}

_SUFFIX = re.compile(r"\s+(COUNTY|PARISH|BOROUGH|CENSUS AREA|MUNICIPALITY|CITY AND BOROUGH|MUNICIPIO|PLANNING REGION)$")


def county_key(name):
    """Normalise a county name for matching: 'De Kalb County' -> 'DEKALB'.

    Independent cities keep the word CITY ('Richmond city' -> 'RICHMONDCITY'), so
    they do not collide with a same-named county ('Richmond County' -> 'RICHMOND').
    """
    if pd.isna(name):
        return None
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().upper().strip()
    s = re.sub(r"[.'`]", "", s).replace("-", " ")
    s = _SUFFIX.sub("", s)
    s = re.sub(r"^SAINTE\s", "STE ", s)
    s = re.sub(r"^SAINT\s", "ST ", s)
    return re.sub(r"\s+", "", s)


def ownership_category(x):
    x = str(x)
    if "Proprietary" in x or "Physician" in x:
        return "For-profit"
    if "Voluntary non-profit" in x:
        return "Nonprofit"
    if "Government" in x or "Tribal" in x:
        return "Government"
    return "Unknown"


def _ccn(s):
    return s.astype(str).str.replace(r"\.0$", "", regex=True).str.strip().str.zfill(6)


def load_svi_county(path=None) -> pd.DataFrame:
    """CDC/ATSDR SVI 2022, county level: overall percentile rank and four themes (0-1)."""
    path = path or EXT / "SVI_2022_US_county.csv"
    svi = pd.read_csv(path, dtype=str)
    out = pd.DataFrame({
        "county_fips": svi["FIPS"].str.zfill(5),
        "svi_state": svi["ST_ABBR"],
        "svi_county_name": svi["COUNTY"],
        "county_key": svi["COUNTY"].map(county_key),
    })
    for src, dst in [("RPL_THEMES", "svi_overall"), ("RPL_THEME1", "svi_t1"), ("RPL_THEME2", "svi_t2"),
                     ("RPL_THEME3", "svi_t3"), ("RPL_THEME4", "svi_t4")]:
        out[dst] = pd.to_numeric(svi[src], errors="coerce").replace(SVI_MISSING, np.nan)
    out["county_pop"] = pd.to_numeric(svi["E_TOTPOP"], errors="coerce")
    assert not out.duplicated(["svi_state", "county_key"]).any(), "county key collision in SVI file"
    return out


def load_general_info(path=None) -> pd.DataFrame:
    path = path or RAW / "hospital_general_info.csv"
    g = pd.read_csv(path, dtype=str)
    out = pd.DataFrame({
        "ccn": _ccn(g["Facility ID"]),
        "state": g["State"],
        "county_name": g["County/Parish"],
        "city": g["City/Town"].str.upper().str.strip(),
        "zip": g["ZIP Code"].str.zfill(5),
        "hospital_type": g["Hospital Type"],
        "ownership_cat": g["Hospital Ownership"].map(ownership_category),
    })
    return out.drop_duplicates("ccn")


def load_payments(path=None) -> pd.DataFrame:
    """CMS Medicare Inpatient Hospitals by Provider: total Medicare payments and provider ZIP."""
    path = path or EXT / "medicare_inpatient_by_provider.csv"
    p = pd.read_csv(path, dtype=str, low_memory=False)
    out = pd.DataFrame({
        "ccn": _ccn(p["Rndrng_Prvdr_CCN"]),
        "pay": pd.to_numeric(p["Tot_Mdcr_Pymt_Amt"], errors="coerce"),
        "pay_state": p["Rndrng_Prvdr_State_Abrvtn"],
        "pay_zip": p["Rndrng_Prvdr_Zip5"].str.zfill(5),
        "pay_discharges": pd.to_numeric(p["Tot_Dschrgs"], errors="coerce"),
    })
    return out.drop_duplicates("ccn")


def load_case_info(path) -> pd.DataFrame:
    """Total Medicare cases in the performance period, from the supplemental file's case sheet.

    The sheet has one "Total cases in FY ...." column per fiscal year, each counting
    the cases in that year's MedPAR file that fall inside the performance period
    (so the first and last years are partial). Their sum is the hospital's total
    Medicare cases over the performance period.
    """
    xl = pd.ExcelFile(path)
    sheet = next((s for s in xl.sheet_names if "case info" in s.lower() and "description" not in s.lower()), None)
    if sheet is None:
        return pd.DataFrame(columns=["ccn", "total_cases"])
    ci = pd.read_excel(xl, sheet_name=sheet, header=1)
    ci.columns = [str(c).strip() for c in ci.columns]
    tot = [c for c in ci.columns if c.lower().startswith("total cases in fy")]
    cases = ci[tot].apply(pd.to_numeric, errors="coerce").sum(axis=1, min_count=1)
    out = pd.DataFrame({"ccn": _ccn(ci[ci.columns[0]]), "total_cases": cases})
    return out[out["ccn"].str.fullmatch(r"\d{6}")].drop_duplicates("ccn")


def load_zcta_county(path=None) -> pd.DataFrame | None:
    """Census 2020 ZCTA-to-county relationship file -> for each ZCTA, the county with most land.

    The file uses 2020 counties, so Connecticut ZCTAs carry the eight legacy
    counties, which are not in SVI 2022; they are dropped downstream.
    """
    path = path or EXT / "census_zcta_county" / "tab20_zcta520_county20_natl.txt"
    if not Path(path).exists():
        return None
    z = pd.read_csv(path, sep="|", dtype=str, encoding="utf-8-sig")
    z = z[z["GEOID_ZCTA5_20"].notna() & z["GEOID_COUNTY_20"].notna()].copy()
    z["part"] = pd.to_numeric(z["AREALAND_PART"], errors="coerce").fillna(0)
    z = z.sort_values(["GEOID_ZCTA5_20", "part", "GEOID_COUNTY_20"], ascending=[True, False, True])
    z = z.drop_duplicates("GEOID_ZCTA5_20")
    return z.rename(columns={"GEOID_ZCTA5_20": "zcta", "GEOID_COUNTY_20": "county_fips"})[["zcta", "county_fips"]]


def load_ct_towns() -> dict:
    """Connecticut town -> 2022 planning-region FIPS (see CT_TOWN_FIPS)."""
    return dict(CT_TOWN_FIPS)


def load_hsaf(path=None) -> pd.DataFrame | None:
    """CMS Hospital Service Area File: Medicare inpatient cases by hospital and beneficiary ZIP.

    CMS suppresses cells with 1 to 10 cases (shown as '*'); `cases` is NaN there.
    Rows with no usable ZIP code are kept with zip == "" so that their cases
    count as unmapped instead of disappearing.
    """
    if path is None:
        base = EXT / "hsaf_2023" / "Hospital_Service_Area_2023.csv"
        path = base if base.exists() else base.with_name(base.name + ".gz")      # the archive ships the gzip
    if not Path(path).exists():
        return None
    h = pd.read_csv(path, dtype=str)
    h.columns = [c.strip() for c in h.columns]
    out = pd.DataFrame({
        "ccn": h["MEDICARE_PROV_NUM"].str.strip().str.zfill(6),
        "zip": h["ZIP_CD_OF_RESIDENCE"].str.strip(),
        "cases": pd.to_numeric(h["TOTAL_CASES"].str.strip().replace("*", np.nan), errors="coerce"),
    })
    out["zip"] = out["zip"].where(out["zip"].str.fullmatch(r"\d{5}", na=False), "")
    return out.reset_index(drop=True)


def patient_origin_index(hsaf: pd.DataFrame, zcta_county: pd.DataFrame, svi: pd.DataFrame,
                         value_col: str = "svi_overall", suppressed_as=None) -> pd.DataFrame:
    """Case-weighted mean county index of the ZIP codes a hospital's Medicare inpatients live in.

    Each beneficiary ZIP code is assigned to a county through the Census ZCTA
    relationship file and takes that county's index value. `suppressed_as=None`
    uses only the published (11 or more) cells; a number assigns that many cases
    to every suppressed cell (1 and 10 are the bounds CMS's rule allows).

    Returns one row per hospital: ccn, po_index, po_cases (cases used as weights),
    po_mapped_share (share of those cases in ZIP codes linked to a county that has
    the index).
    """
    h = hsaf.copy()
    h["w"] = h["cases"] if suppressed_as is None else h["cases"].fillna(float(suppressed_as))
    h = h[h["w"].notna() & (h["w"] > 0)]
    h = h.merge(zcta_county.rename(columns={"zcta": "zip", "county_fips": "res_county"}), on="zip", how="left")
    val = svi.set_index("county_fips")[value_col]
    h["v"] = h["res_county"].map(val)
    ok = h["v"].notna()
    tot = h.groupby("ccn")["w"].sum().rename("po_cases")
    mapped = h[ok].groupby("ccn")["w"].sum().rename("mapped")
    num = (h.loc[ok, "v"] * h.loc[ok, "w"]).groupby(h.loc[ok, "ccn"]).sum().rename("num")
    out = pd.concat([tot, mapped, num], axis=1).fillna({"mapped": 0.0})
    out["po_index"] = out["num"] / out["mapped"].where(out["mapped"] > 0)
    out["po_mapped_share"] = out["mapped"] / out["po_cases"]
    return out.reset_index()[["ccn", "po_index", "po_cases", "po_mapped_share"]]


def load_svi_zcta(path=None) -> pd.DataFrame | None:
    """CDC/ATSDR SVI 2022 for ZIP Code Tabulation Areas: zcta, svi_zcta (overall rank among ZCTAs; NaN when not ranked)."""
    if path is None:
        base = EXT / "svi_zcta" / "SVI_2022_US_ZCTA.csv"
        path = base if base.exists() else base.with_name(base.name + ".gz")      # the archive ships the gzip
    if not Path(path).exists():
        return None
    z = pd.read_csv(path, dtype=str, usecols=["FIPS", "RPL_THEMES"], encoding="utf-8-sig")
    v = pd.to_numeric(z["RPL_THEMES"], errors="coerce")
    return pd.DataFrame({"zcta": z["FIPS"].str.strip().str.zfill(5), "svi_zcta": v.where(v >= 0)})


def patient_origin_index_zip(hsaf: pd.DataFrame, svi_zcta: pd.DataFrame, suppressed_as=None) -> pd.DataFrame:
    """Case-weighted mean ZCTA-level SVI of the ZIP codes a hospital's Medicare inpatients live in.

    Same construction as patient_origin_index, but each ZIP code takes the SVI rank of
    its own tabulation area instead of its county's rank, so hospitals that draw from
    different neighborhoods of one county get different values. Returns ccn,
    po_zip_index, po_zip_mapped_share (share of cases in ZIP codes with a ZCTA rank).
    """
    h = hsaf.copy()
    h["w"] = h["cases"] if suppressed_as is None else h["cases"].fillna(float(suppressed_as))
    h = h[h["w"].notna() & (h["w"] > 0)]
    h["v"] = h["zip"].map(svi_zcta.set_index("zcta")["svi_zcta"])
    ok = h["v"].notna()
    tot = h.groupby("ccn")["w"].sum().rename("tot")
    mapped = h[ok].groupby("ccn")["w"].sum().rename("mapped")
    num = (h.loc[ok, "v"] * h.loc[ok, "w"]).groupby(h.loc[ok, "ccn"]).sum().rename("num")
    out = pd.concat([tot, mapped, num], axis=1).fillna({"mapped": 0.0})
    out["po_zip_index"] = out["num"] / out["mapped"].where(out["mapped"] > 0)
    out["po_zip_mapped_share"] = out["mapped"] / out["tot"]
    return out.reset_index()[["ccn", "po_zip_index", "po_zip_mapped_share"]]


def own_county_share(hsaf: pd.DataFrame, zcta_county: pd.DataFrame, hosp: pd.DataFrame) -> pd.Series:
    """Share of a hospital's published, county-assigned HSAF cases whose ZIP code is assigned to the hospital's own county.

    The denominator is the published cases in ZIP codes that could be assigned to a
    county (cases in unmapped ZIP codes, under 1% overall, are left out).

    Defined only for hospitals whose county is the assigned county of at least one
    ZIP code. That leaves out Connecticut (ZIP codes carry the former counties,
    hospitals the 2022 planning regions) and independent cities whose ZIP codes
    are all assigned to the surrounding county.
    """
    h = hsaf[hsaf["cases"].notna()].merge(
        zcta_county.rename(columns={"zcta": "zip", "county_fips": "res_county"}), on="zip", how="left")
    h = h.merge(hosp[["ccn", "county_fips"]], on="ccn", how="inner")
    h = h[h["res_county"].notna() & h["county_fips"].isin(set(zcta_county["county_fips"]))]
    same = h["cases"].where(h["res_county"] == h["county_fips"], 0.0)
    return (same.groupby(h["ccn"]).sum() / h.groupby("ccn")["cases"].sum()).rename("own_county_share")


def link_counties(hosp: pd.DataFrame, svi: pd.DataFrame, zcta_county=None, ct_towns=None) -> pd.DataFrame:
    """Add county_fips and link_method to `hosp` (needs state, county_name, city, pay_state, pay_zip)."""
    by_key = {(s, k): f for s, k, f in zip(svi["svi_state"], svi["county_key"], svi["county_fips"])}
    fips, how = [], []
    zc = dict(zip(zcta_county["zcta"], zcta_county["county_fips"])) if zcta_county is not None else {}
    svi_fips = set(svi["county_fips"])
    for r in hosp.itertuples(index=False):
        f, m = None, None
        if isinstance(r.state, str):
            if r.state == "CT":
                if ct_towns is not None and isinstance(r.city, str):
                    town = CT_VILLAGE_TO_TOWN.get(r.city, r.city)
                    f = ct_towns.get(town)
                    m = "ct_town" if f else None
            else:
                k = county_key(r.county_name)
                k = COUNTY_ALIASES.get((r.state, k), k)
                f = by_key.get((r.state, k))
                m = "county_name" if f else None
        if f is None and isinstance(r.pay_zip, str) and r.pay_state != "CT":
            f = zc.get(r.pay_zip)
            m = "zip" if f else None
        if f is not None and f not in svi_fips:
            f, m = None, None
        fips.append(f)
        how.append(m)
    out = hosp.copy()
    out["county_fips"] = fips
    out["link_method"] = how
    return out


def load_zcta_overlap(path=None) -> dict | None:
    """ZCTA -> set of every county the ZCTA touches (Census 2020 relationship file)."""
    path = path or EXT / "census_zcta_county" / "tab20_zcta520_county20_natl.txt"
    if not Path(path).exists():
        return None
    z = pd.read_csv(path, sep="|", dtype=str, encoding="utf-8-sig")
    z = z[z["GEOID_ZCTA5_20"].notna() & z["GEOID_COUNTY_20"].notna()]
    return z.groupby("GEOID_ZCTA5_20")["GEOID_COUNTY_20"].apply(set).to_dict()


def reconcile_counties(hosp: pd.DataFrame, svi: pd.DataFrame, hsaf, zcta_county, overlap) -> pd.DataFrame:
    """Settle conflicts between the county CMS names for a hospital and the hospital's ZIP code.

    A conflict is a hospital linked by county name for which a ZIP code on record
    (payment file first, then General Information) lies in a ZIP Code Tabulation Area that does not
    touch the named county at all. For each conflict the two candidates are the
    named county and the county that holds most of that ZIP area's land; the
    hospital is assigned to the candidate in which more of its published Hospital
    Service Area File cases live. With no published cases the named county stays.
    Reassigned hospitals get link_method "reassigned"; the named county is kept in
    county_fips_named, and county_conflict marks every hospital with a conflict,
    whether or not it was reassigned.
    """
    out = hosp.copy()
    out["county_fips_named"] = out["county_fips"]
    out["county_conflict"] = False
    if hsaf is None or zcta_county is None or overlap is None:
        return out
    zc = dict(zip(zcta_county["zcta"], zcta_county["county_fips"]))
    have = set(svi["county_fips"])
    pub = hsaf[hsaf["cases"].notna()].copy()
    pub["res_county"] = pub["zip"].map(zc)
    by_res = pub.groupby(["ccn", "res_county"])["cases"].sum()
    for i, r in out[out["link_method"] == "county_name"].iterrows():
        for zp in (r["pay_zip"], r["zip"]):
            if not (isinstance(zp, str) and zp in overlap) or r["county_fips"] in overlap[zp]:
                continue
            alt = zc.get(zp)
            out.at[i, "county_conflict"] = True
            if alt in have and by_res.get((r["ccn"], alt), 0.0) > by_res.get((r["ccn"], r["county_fips"]), 0.0):
                out.at[i, "county_fips"] = alt
                out.at[i, "link_method"] = "reassigned"
            break
    return out


def facility_err(E, N, elig, weighted=True):
    """Facility-level ERR: mean of the hospital's eligible measure ERRs.

    weighted=True weights each measure by its eligible discharges.
    """
    ok = elig & np.isfinite(E)
    w = np.where(ok, N if weighted else 1.0, 0.0)
    num = (np.where(ok, E, 0.0) * w).sum(axis=1)
    den = w.sum(axis=1)
    return np.where(den > 0, num / np.where(den > 0, den, 1.0), np.nan)


def build(supplemental=None, adi=True) -> pd.DataFrame:
    """One row per hospital in the HRRP supplemental file, with geography, SVI and weights."""
    supplemental = supplemental or RAW / "hrrp_impact_file.xlsx"
    df = H.load_supplemental(supplemental)
    df = df.merge(load_case_info(supplemental), on="ccn", how="left")
    df = df.merge(load_general_info(), on="ccn", how="left")
    df = df.merge(load_payments(), on="ccn", how="left")
    svi = load_svi_county()
    hsaf, zc = load_hsaf(), load_zcta_county()
    df = link_counties(df, svi, zc, load_ct_towns())
    df = reconcile_counties(df, svi, hsaf, zc, load_zcta_overlap())
    df = df.merge(svi.drop(columns=["county_key"]), on="county_fips", how="left")
    df["state"] = df["state"].fillna(df["pay_state"])
    df["region"] = df["state"].map(REGION)
    df["ownership_cat"] = df["ownership_cat"].fillna("Unknown")
    N, E, M, D, EL = H.matrices(df)
    df["n_eligible_measures"] = EL.sum(axis=1)
    df["mean_err"] = facility_err(E, N, EL, weighted=True)
    df["mean_err_unweighted"] = facility_err(E, N, EL, weighted=False)
    if adi:
        files = sorted((EXT / "adi").glob("*Block_Group*.csv"))
        if files:
            a = pd.read_csv(files[0], dtype=str)
            a["county_fips"] = a["FIPS"].str.zfill(12).str[:5]
            a["adi"] = pd.to_numeric(a["ADI_NATRANK"], errors="coerce")
            med = a.dropna(subset=["adi"]).groupby("county_fips")["adi"].median().rename("adi_county")
            df = df.merge(med, on="county_fips", how="left")
    if "adi_county" not in df:
        df["adi_county"] = np.nan
    if hsaf is not None and zc is not None:
        po = patient_origin_index(hsaf, zc, svi).rename(columns={"po_index": "svi_po"})
        df = df.merge(po, on="ccn", how="left")
        df = df.merge(own_county_share(hsaf, zc, df).reset_index(), on="ccn", how="left")
    else:
        for c in ("svi_po", "po_cases", "po_mapped_share", "own_county_share"):
            df[c] = np.nan
    zsvi = load_svi_zcta()
    if hsaf is not None and zsvi is not None:
        pz = patient_origin_index_zip(hsaf, zsvi).rename(columns={"po_zip_index": "svi_po_zip"})
        df = df.merge(pz, on="ccn", how="left")
    else:
        df["svi_po_zip"], df["po_zip_mapped_share"] = np.nan, np.nan
    return df
