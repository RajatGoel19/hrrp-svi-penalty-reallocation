# v2.0.0: corrected analysis

This release corrects two errors in releases 1.0.0 to 1.0.7 and replaces the single notebook with small modules. Results from earlier
releases should not be used.

## What was wrong

1. The 25-discharge eligibility rule was missing. CMS counts a measure toward a hospital's own penalty only when the hospital has at
   least 25 eligible discharges for it. The earlier code counted every reported measure. The recomputed payment adjustment factor was
   close on average (mean absolute error 0.00015; 92.9% of hospitals within 0.0005) but put
   253 hospitals in the wrong penalty status and gave a penalized share of 86.8%
   against the published 78.2%. The earlier results that depended on penalty status (12.7% of hospitals
   changing status; penalized share rising from 78.6% to 90.9%) were produced by this error.
2. County linkage merged independent cities with same-named counties, and the cohort excluded 113 hospitals, 94 of
   which are in the corrected cohort.

## What changed

- `hrrp_sim.py` applies both calculation rules. The published payment adjustment factor is now reproduced exactly for all
  2,945 hospitals in FY 2026 and all 2,980 in FY 2025, as are all 30 peer-group medians, the peer
  groups and the per-measure penalty indicators.
- County linkage rebuilt (2,941 of 2,945 hospitals linked; cohort 2,926). Where the named county conflicts
  with a ZIP code on record (7 hospitals), the county is settled by where the hospital's patients live
  (6 reassigned).
- Hospital volume is the number of Medicare cases over the whole performance period.
- New analyses: a supplement design (dual-share groups split at median SVI), a patient-origin SVI from the Hospital Service Area File,
  FY 2025, county-level bootstrap intervals in which both designs are rebuilt in every resample, the cross-tabulation of SVI fifth by
  dual-share group, and regression models with cross-validated fit.
- Removed: the simplified flag-rate analysis and its figure.

## Corrected headline results (FY 2026)

- Replacement moves 3.7% of penalty dollars; penalties fall 8.9% for the fifth of hospitals
  in the most vulnerable counties and rise 10.0% in the highest dual-share peer group.
- The supplement design lowers penalties 4.5% in the most vulnerable fifth and leaves the highest dual-share
  group unchanged (0.0%).
- Penalty status changes for 2.3% of hospitals; the penalized share goes from 78.7% to 78.9%.
- County SVI alone explains 1.8% of the variation in facility-level ERR and dual share alone 5.1%.

## New bundled data

CMS Hospital Service Area File 2023 (gzip), the Census 2020 ZCTA to county relationship file, and the CMS FY 2025 HRRP supplemental
data file.
