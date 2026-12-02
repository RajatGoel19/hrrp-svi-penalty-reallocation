# v2.0.2: interval form and documentation

No change to any point estimate.

- All reported intervals are the estimate plus or minus 1.96 standard deviations of the resampled values. The bias-corrected form is no longer used for dollars moved and status changes, because its lower limit rested on single resamples; every form remains in `outputs/results.json`.
- `outputs/tables/hospital_level_results.csv`: the patient-origin column now follows the 90% coverage rule used in the analysis.
- Documentation brought in line with the code (ZIP-level index, paired comparisons, bootstrap diagnostics).
