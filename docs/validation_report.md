# Data Validation Report

## 1. Purpose

This document records the validation results for the canonical men's T20/IT20 dataset generated from Cricsheet JSON match files.

The purpose of validation is to ensure that the processed match, innings, and delivery datasets are structurally consistent, internally valid, and suitable for use by the Contextual Player Value Index (PVI) analytical engine.

---

## 2. Dataset Scope

The dataset contains men's T20 and IT20 matches extracted from the Cricsheet men's JSON archive.

| Dataset    |   Records |
| ---------- | --------: |
| Matches    |    11,017 |
| Innings    |    22,025 |
| Deliveries | 2,514,237 |

The processed datasets are:

- `data/processed/match_metadata.csv`
- `data/processed/innings.csv`
- `data/processed/deliveries.csv`

---

## 3. Overall Validation Result

The full validation command checked all 11,017 men's T20/IT20 match JSON files indexed by `data/processed/match_metadata.csv`. The validator checks the raw Cricsheet match structures and delivery-level consistency; it is not, by itself, a complete re-validation of every processed CSV column.

| Validation Metric                 |    Result |
| --------------------------------- | --------: |
| Matches tested                    |    11,017 |
| Valid matches                     |    11,017 |
| Invalid matches                   |         0 |
| Total errors                      |         0 |
| Total warnings                    |         0 |
| Total deliveries                  | 2,514,237 |
| Legal deliveries                  | 2,418,780 |
| Wicket events                     |   138,084 |
| Wickets lost                      |   137,884 |
| Duplicate canonical delivery keys |         0 |

### Final Status

**PASS**

All 11,017 indexed men's T20/IT20 source matches passed the implemented validation checks.

There were:

- 0 invalid matches
- 0 validation errors
- 0 validation warnings
- 0 duplicate canonical delivery keys

---

## 4. Validation Checks

The full validator (`python -m src.data_pipeline.validate_dataset full`) checks the indexed raw Cricsheet JSON files.

### 4.1 Match Structure

- Exactly two teams are present.
- Match gender is `male`.
- Match type is `T20` or `IT20`.
- At least one innings is present.

### 4.2 Innings Structure

- The innings batting team belongs to the match teams.
- Over records contain an over number.
- Overs are in ascending order and do not repeat consecutively.
- Innings-level delivery, run, legal-delivery, and wicket-event counts are accumulated.

### 4.3 Delivery Structure

- Batter, bowler, and non-striker fields are present.
- Canonical delivery keys are checked for duplicates using the match ID, innings number, over number, and delivery sequence within the over.
- Delivery run components reconcile: batter runs plus extras equal total runs.
- Categorized extras reconcile with `runs.extras`.
- Unknown extras categories are reported as warnings.
- Legal deliveries are identified by the absence of wides and no-balls.

### 4.4 Wicket Classification

All wicket records are counted as wicket events. Wickets lost are counted separately.

The validator excludes these non-dismissal events from wickets lost:

- `retired hurt`
- `retired not out`

The following remains a dismissal and counts as a wicket lost:

- `retired out`

For the full dataset, the reconciliation is:

```text
Wicket events                         138,084
Less: retired hurt                       191
Less: retired not out                      9
                                      -------
Wickets lost                          137,884
```

### 4.5 Validation Scope and Limitations

This validator checks the raw Cricsheet JSON match data selected through the canonical metadata index. It does not independently validate every field in the processed CSV files, nor does it prove that every cricket-specific edge case is semantically correct.

Separate dataset-building and CSV integrity checks were performed during the pipeline process. Their results should be documented separately from the raw JSON validation results.

---

## 5. Reproduction

Run the quick validation on the first 100 indexed matches:

```powershell
python -m src.data_pipeline.validate_dataset quick
```

Run the full validation on all indexed men's T20/IT20 matches:

```powershell
python -m src.data_pipeline.validate_dataset full
```

The full run completed with 11,017 valid matches, zero errors, zero warnings, and zero duplicate canonical delivery keys.
