# Peer grouping by community social vulnerability in the Hospital Readmissions Reduction Program

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.21269651.svg)](https://doi.org/10.5281/zenodo.21269651)

### Related publications by the author

- Goel R. *Readability and Clinical Accuracy of AI-Generated Hospital Discharge Instructions: An Audit of Three Large Language Models.* International Journal for Quality in Health Care. 2026. [doi:10.1093/intqhc/mzag140](https://doi.org/10.1093/intqhc/mzag140)
- Goel R. *Assessing the Readability of AI-Generated Medication Counselling for Common Medicaid Drug Classes.* Proc (Bayl Univ Med Cent). 2026. [PMID 42454787](https://pubmed.ncbi.nlm.nih.gov/42454787/) · [doi:10.1080/08998280.2026.2703446](https://doi.org/10.1080/08998280.2026.2703446)

Medicare's Hospital Readmissions Reduction Program (HRRP) compares each hospital's excess readmission ratios with the median of a
peer group, and the peer groups are fifths of hospitals by the share of dually eligible patients. This repository reproduces the
published payment adjustment for every hospital from public files and then asks what would change if the peer groups were built on
the CDC/ATSDR Social Vulnerability Index (SVI) of the hospital's county, either in place of dual share or in addition to it. It is
a policy simulation. It makes no causal claim and does not treat SVI as a better predictor of readmissions.

## Correction notice (version 2.0.0, November 2026)

Releases 1.0.0 to 1.0.7 contained two errors. Version 2.0.0 corrects both, and the results below replace everything reported
earlier.

1. The earlier code left out the program's eligibility rule: a measure counts toward a hospital's own penalty only when the hospital
   has at least 25 eligible discharges for it. Without the rule the recomputed payment adjustment factor was close on average (mean
   absolute error 0.00015) but gave the wrong penalty status for 253 hospitals and a penalized
   share of 86.8% against the published 78.2%. The earlier headline results that
   penalty status would change for 12.7% of hospitals and that the penalized share would rise from 78.6% to 90.9% were artifacts of
   that error and are withdrawn. So are the earlier dollar figure ($14.1 million, 3.8%) and regression coefficients.
2. The earlier county linkage merged some independent cities with counties of the same name (for example St. Louis city with
   St. Louis County), and the earlier cohort excluded 113 hospitals. The linkage was rebuilt and now covers 2,941 of
   2,945 hospitals; 94 of the hospitals excluded before are in the corrected cohort, which leaves out
   19 (4 with no location in any file and 15 with no Medicare payment record).

With both rules of the CMS calculation in place (see Method), the published factor is reproduced exactly for all
2,945 hospitals in fiscal year (FY) 2026 and all 2,980 in FY 2025.

## Results in brief

FY 2026, 2,926 hospitals with a county SVI and Medicare payment data. Total penalty dollars are held constant in every design.
Intervals come from 2,000 resamples of counties (see Method, Uncertainty).

- Replacing dual-share groups with fifths of county SVI moves 3.7% of penalty dollars between hospitals
  (95% interval, 2.6% to 4.1%).
- Penalties fall 8.9% for the fifth of hospitals in the most vulnerable counties and rise
  10.0% for hospitals in the highest dual-share peer group. The two measures pick out different hospitals
  (Spearman correlation 0.30).
- Splitting each existing dual-share group at its median SVI (the supplement design) lowers penalties 4.5% in
  the most vulnerable fifth and leaves the highest dual-share group unchanged (0.0%).
- Penalty status changes for 2.3% of hospitals under replacement (38 newly penalized,
  30 no longer penalized); 75% of these hospitals have fewer
  Medicare cases than the median hospital.
- County SVI explains less of the variation in a facility-level excess readmission ratio than dual share does (R² 0.018
  against 0.051), and its coefficient is indistinguishable from zero once dual share, ownership, region and volume are
  included.
- In FY 2025 the direction is the same but relief for the most vulnerable fifth is smaller and uncertain
  (−4.6%; 95% interval, −9.8 to 0.6, in percent), while the increase for the highest dual-share group is
  12.9%.

Change by fifth of county SVI (1 = least vulnerable, 5 = most vulnerable):

| SVI fifth | Hospitals | Mean reduction now, % | Replacement: change, percentage points | Replacement: change in penalty dollars, % | Supplement: change in penalty dollars, % |
|---|---|---|---|---|---|
| 1 | 589 | 0.340 | 0.027 (0.007 to 0.048) | 6.8 (1.3 to 12.4) | 6.8 (3.4 to 10.2) |
| 2 | 586 | 0.325 | 0.018 (0.000 to 0.037) | 4.7 (−0.7 to 10.0) | 6.7 (3.2 to 10.2) |
| 3 | 585 | 0.332 | 0.018 (−0.001 to 0.038) | 4.3 (−1.2 to 9.9) | −1.7 (−3.9 to 0.4) |
| 4 | 585 | 0.376 | −0.012 (−0.039 to 0.016) | −3.5 (−9.1 to 2.2) | −3.7 (−5.5 to −1.8) |
| 5 | 581 | 0.356 | −0.037 (−0.059 to −0.015) | −8.9 (−14.3 to −3.5) | −4.5 (−8.0 to −0.9) |

Change by current dual-share peer group (1 = lowest share, 5 = highest share):

| Dual group | Hospitals | Mean reduction now, % | Replacement: change, percentage points | Replacement: change in penalty dollars, % | Supplement: change in penalty dollars, % |
|---|---|---|---|---|---|
| 1 | 583 | 0.352 | −0.006 (−0.019 to 0.007) | −3.1 (−7.1 to 1.0) | −0.4 (−3.0 to 2.1) |
| 2 | 587 | 0.366 | −0.019 (−0.037 to 0.000) | −4.9 (−9.1 to −0.6) | −1.5 (−3.9 to 0.9) |
| 3 | 588 | 0.344 | −0.012 (−0.029 to 0.005) | −3.6 (−7.9 to 0.6) | 2.4 (0.1 to 4.6) |
| 4 | 588 | 0.334 | 0.007 (−0.011 to 0.025) | 2.0 (−2.6 to 6.6) | 0.3 (−2.3 to 2.9) |
| 5 | 580 | 0.333 | 0.047 (0.027 to 0.067) | 10.0 (4.9 to 15.0) | 0.0 (−2.2 to 2.1) |

Every number above is written by `run_analysis.py` to `outputs/results.json` and `outputs/tables/`.

## Data

All inputs are public and are bundled under `data/`, so nothing is downloaded at run time.

| File | Source | Used for |
|---|---|---|
| `data/raw/hrrp_impact_file.xlsx` | CMS FY 2026 IPPS final rule, HRRP supplemental data file | Payment adjustment factor, dual proportion, peer group, neutrality modifier, and per measure: eligible discharges, ERR, peer-group median, DRG payment ratio |
| `data/raw/fy2025/FY2025_Final_Rule_Supplemental_File.xlsx` | CMS FY 2025 IPPS final rule, HRRP supplemental data file | Replication in a second fiscal year |
| `data/raw/hospital_general_info.csv` | CMS Provider Data Catalog, Hospital General Information | County, ownership |
| `data/external/medicare_inpatient_by_provider.csv` | CMS Medicare Inpatient Hospitals by Provider, 2024 | Total Medicare inpatient payments (payment base), provider ZIP code |
| `data/external/hsaf_2023/Hospital_Service_Area_2023.csv.gz` | CMS Hospital Service Area File, 2023 | Medicare inpatient cases by hospital and beneficiary ZIP code (patient-origin SVI) |
| `data/external/SVI_2022_US_county.csv` | CDC/ATSDR Social Vulnerability Index 2022, counties | Overall and theme percentile ranks |
| `data/external/census_zcta_county/tab20_zcta520_county20_natl.txt` | US Census Bureau, 2020 ZCTA to county relationship file | ZIP code to county |
| `data/external/svi_zcta/SVI_2022_US_ZCTA.csv.gz` | CDC/ATSDR Social Vulnerability Index 2022, ZIP Code Tabulation Areas | ZIP-level patient-origin SVI |
| `data/raw/hospital_readmissions.csv` | CMS Provider Data Catalog, HRRP measure file | Kept for reference; not used by the current analysis |

The Area Deprivation Index (Neighborhood Atlas, 2023, version 4.0.1) is used in one sensitivity analysis. Its terms do not allow
redistribution, so it is not in this repository. Register at the Neighborhood Atlas, download the national block-group file and put
it in `data/external/adi/`; without it that one row is skipped.

Connecticut hospitals are assigned to the 2022 planning regions through a town lookup transcribed from the Census Bureau's
Connecticut county-to-county-subdivision crosswalk (see `CT_TOWN_FIPS` in `hrrp_data.py`).

For 7 hospitals the county named in Hospital General Information conflicts with a ZIP code on record for the
hospital. Each is assigned to whichever of the two candidate counties is home to more of its Medicare inpatients in the Hospital
Service Area File, which moves 6 of them (`reconcile_counties` in `hrrp_data.py`; the hospitals are listed in
`outputs/results.json` under `cohort_fy2026.reassigned`).

## Method

For hospital h in peer group g,

    reduction_h = min(0.03, NM * sum over measures c of [ r_hc * max(0, ERR_hc - M_gc) ])
    payment adjustment factor_h = 1 - reduction_h        (published to four decimals)

where r_hc is the DRG payment ratio, M_gc the peer-group median ERR and NM the neutrality modifier. Two rules govern the calculation:

1. Eligibility. A measure counts toward a hospital's own reduction only with at least 25 eligible discharges (stated in the CMS file).
2. Medians. The peer-group median is taken over every hospital in the group with a reported ERR, including hospitals below 25
   discharges. CMS does not state this; it is the rule that reproduces all 30 published medians, and the alternative reproduces none.

Designs. Replacement: peer groups are fifths of hospitals by county SVI. Supplement: each of the five dual-share groups is split at its
median county SVI (ten groups). In each design the group medians are recomputed and the neutrality modifier is solved again so that
total penalty dollars equal the total under current policy. Penalty dollars are the reduction multiplied by total Medicare inpatient
payments, an approximation to base operating DRG payments; the neutrality modifier this base implies under the CMS rule is
0.9668 against the published 0.9627.

Patient-origin SVI. The case-weighted mean county SVI of the ZIP codes where a hospital's Medicare inpatients live, from the Hospital
Service Area File. CMS suppresses cells of 1 to 10 cases; the analysis is repeated with 1, 5 and 10 cases in every suppressed cell.
A ZIP-level version takes the SVI rank of each ZIP code's own tabulation area, so it varies within a county. With it, penalties in
the most vulnerable fifth of counties change by −3.1%
(−7.8 to 1.6), against −6.3% with the county-based version.

Uncertainty. Counties are resampled with replacement, all hospitals in a county together. In each resample the current design (fifths by
dual share, their medians, the published neutrality modifier) and the alternative design are both rebuilt, and the change is the
difference between them. Hospitals with no county are treated as their own clusters. Applied to the full data, the procedure
returns the published reductions and the reported estimates (`run_analysis.py` checks this). The hospitals are nearly the full population in the program,
so the intervals show how much a result depends on which counties are present. Resampled values are not centered on the estimates (the
median resampled gross reallocation is 4.4%), because medians estimated again in a resample are
noisier and the two designs take their medians from different groups, so the noise does not cancel. For changes in groups of hospitals
each interval is the estimate plus or minus 1.96 standard deviations of the resampled values; for dollars moved and hospitals changing
status it is the bias-corrected percentile interval. All forms are in `outputs/results.json`.

## How to run

    pip install -r requirements.txt
    python run_analysis.py            # about 3 minutes; add --quick for 200 resamples
    python make_figures.py

or open `Paper1_HRRP_Penalty_Reallocation.ipynb` and run all cells, which does the same and displays the tables and figures.

## Repository layout

| Path | Contents |
|---|---|
| `hrrp_sim.py` | The payment-adjustment formula, the two rules, peer-group medians, budget-neutrality solver |
| `hrrp_data.py` | Hospital table: county linkage, SVI, payments, patient-origin SVI |
| `hrrp_analysis.py` | Peer-group designs, summaries, county bootstrap, regression models |
| `run_analysis.py` | Runs every analysis; writes `outputs/results.json` and `outputs/tables/` |
| `make_figures.py` | Draws `outputs/figures/` |
| `Paper1_HRRP_Penalty_Reallocation.ipynb` | Executed notebook that calls the modules and shows the results |
| `CODE_SUMMARY.md` | What each function does |
| `data/` | Public input files |
| `outputs/` | Results, tables and figures from the current code |

## Limitations

- County SVI describes where a hospital is located. Hospitals in the same county share a value, and the patient-origin index is still
  built from county values.
- Dollar amounts rest on an approximate payment base.
- The excess readmission ratios come from CMS's national hierarchical models; re-estimating them within new peer groups would need
  patient-level claims.
- FY 2026 and FY 2025 measures cover traditional Medicare. From FY 2027 CMS adds Medicare Advantage patients to the measures and uses a
  2-year performance period; this repository does not yet analyze FY 2027.
- The simulation is static and does not model how hospitals would respond.

## Citation and license

Cite the archive through its DOI, [10.5281/zenodo.21269651](https://doi.org/10.5281/zenodo.21269651); see `CITATION.cff`. Code is under
the MIT license. The bundled CMS, CDC/ATSDR and Census files are US government works in the public domain.
