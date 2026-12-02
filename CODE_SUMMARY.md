# Code summary

The analysis is three modules, a runner, and a figure script. The notebook calls the same functions.

## hrrp_sim.py (the CMS formula)

| Function | Purpose |
|---|---|
| `load_supplemental(path)` | Reads a CMS HRRP supplemental data file into one row per hospital: payment adjustment factor, dual proportion, peer group, neutrality modifier and, per measure, eligible discharges, ERR, published peer-group median, DRG payment ratio and penalty indicator |
| `matrices(df)` | Returns hospital-by-measure arrays: discharges, ERR, published medians, DRG ratios and the eligibility mask (25 or more discharges) |
| `excess(E, D, M, elig)` | Sum over eligible measures of DRG ratio times max(0, ERR minus median) |
| `reduction(neutrality, exc)` | min(0.03, neutrality times excess) |
| `is_penalized(red)` | True when the four-decimal payment adjustment factor is below 1 |
| `group_medians(E, groups)` | Median ERR per group and measure over every reported ERR, as CMS does |
| `solve_neutrality(exc, weights, target)` | Bisection for the modifier that makes weighted total reductions equal a target |
| `quantile_groups(values, n)` | Equal-count groups; tied values share a group |

## hrrp_data.py (the hospital table)

| Function | Purpose |
|---|---|
| `county_key(name)` | Normalizes county names for matching and keeps independent cities distinct from same-named counties |
| `load_svi_county`, `load_general_info`, `load_payments`, `load_case_info` | Readers for the SVI, Hospital General Information, Medicare payments and the case-count sheet |
| `load_zcta_county()`, `load_zcta_overlap()` | Census relationship file reduced to one county per ZIP Code Tabulation Area (largest land share), and the set of counties each area touches |
| `link_counties(...)` | County by name, then Connecticut town, then provider ZIP code; records the method used |
| `reconcile_counties(...)` | Where the named county and the hospital's ZIP code conflict, assigns the county that is home to more of the hospital's Medicare inpatients |
| `load_hsaf()`, `patient_origin_index(...)`, `own_county_share(...)` | Hospital Service Area File and the patient-origin SVI built from it |
| `load_svi_zcta()`, `patient_origin_index_zip(...)` | ZIP Code Tabulation Area SVI ranks and the ZIP-level patient-origin index |
| `facility_err(E, N, elig)` | Discharge-weighted mean ERR over eligible measures |
| `build(supplemental=None)` | One row per hospital with everything above |

## hrrp_analysis.py (designs and inference)

| Function | Purpose |
|---|---|
| `simulate(df, groups, weight_col, neutral)` | Applies a peer grouping; returns each hospital's actual and counterfactual reduction, change in percentage points and dollars, and penalty status |
| `totals(res)`, `by_group(res)` | Gross and net reallocation, penalized shares, status changes; per-group summaries |
| `groups_quantile`, `groups_fixed_fifths`, `groups_dual_by_index_half`, `groups_composite` | The peer-group definitions |
| `county_bootstrap(df, group_fn, ...)` | Resamples counties, rebuilds the current design and the alternative in each resample, and returns the estimate, the standard deviation of the resampled values and 95% intervals (estimate plus or minus 1.96 SD; percentile, basic and bias-corrected forms as well) |
| `ols_cluster`, `nested_models`, `cv_r2` | County-clustered linear models and cross-validated R squared with whole counties held out |

## run_analysis.py

`run(reps)` builds the FY 2026 table, checks the reproduction (`validate`), describes the cohort (`cohort_tables`, `characteristics`),
runs the replacement design in detail (`main_design`), every other design (`alternative_designs`), the patient-origin analysis
(`patient_origin`, plus the ZIP-level version), the regression models (`association_models`), the FY 2025 replication of both main
designs, paired comparisons between designs on the same resamples (`paired_difference`) and two bootstrap diagnostics, then writes `outputs/results.json` and
the CSV tables.

## make_figures.py

`figure1` (change in penalty dollars by SVI fifth and by dual-share group, both designs), `figure_s1` (SVI fifth by dual group) and
`figure_s2` (distribution of hospital-level changes).
