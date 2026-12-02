# v2.0.1: ZIP-level patient-origin index and interval refinements

No change to the corrected point estimates of v2.0.0 for the main designs.

- Added a patient-origin index built from ZIP Code Tabulation Area SVI ranks (CDC/ATSDR SVI 2022, bundled as gzip), which varies within a county.
- Added the supplement design for FY 2025, a no-peer-grouping benchmark, and paired comparisons between designs on the same resamples.
- Intervals: estimate plus or minus 1.96 standard deviations of the resampled values for changes in groups of hospitals; bias-corrected percentile intervals for dollars moved and hospitals changing status. All interval forms are in `outputs/results.json`.
- Tie handling at group cut points is now deterministic (a value equal to a cut point goes to the lower group).
