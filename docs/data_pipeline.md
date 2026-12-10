# Data Pipeline Storage & Reproduction Guide

## 1. Purpose

This document describes the storage structure, processing workflow, and reproduction steps for the men's T20/IT20 Cricsheet data pipeline used by the Contextual Player Value Index (PVI) Engine.

The data pipeline is responsible for:

1. Acquiring and storing raw Cricsheet match JSON files.
2. Building an inventory of available matches.
3. Parsing match metadata, innings, and ball-by-ball deliveries.
4. Building canonical processed datasets.
5. Validating parsed data and dataset integrity.
6. Creating deterministic development samples.
7. Providing a Python data-access interface for downstream analytical modules.

The initial dataset scope is men's T20/IT20 matches. Expansion to women's T20, ODI, and Test formats is planned separately.

## 2. Storage Structure

```text
contextual-pvi-engine/
├── data/
│   ├── raw/
│   │   └── cricsheet/
│   │       ├── archive/
│   │       │   └── all_male_json.zip
│   │       └── matches/
│   │           └── *.json
│   ├── processed/
│   │   ├── match_inventory.csv
│   │   ├── match_metadata.csv
│   │   ├── innings.csv
│   │   └── deliveries.csv
│   └── sample/
│       └── deliveries_sample_*.csv
├── docs/
│   ├── data_dictionary.md
│   ├── validation_report.md
│   └── data_pipeline.md
└── src/
    └── data_pipeline/
        ├── inventory.py
        ├── parser.py
        ├── build_dataset.py
        ├── create_sample.py
        ├── validate_dataset.py
        └── data_access.py
```

### 2.1 Raw data

- `data/raw/cricsheet/archive/` stores the downloaded Cricsheet archive.
- `data/raw/cricsheet/matches/` stores the extracted match JSON files.
- Raw source files are retained as inputs to the reproducible pipeline and are not committed to Git.

### 2.2 Processed data

| File | Purpose |
|---|---|
| `match_inventory.csv` | Staging inventory of discovered source matches |
| `match_metadata.csv` | One row per match with match-level metadata |
| `innings.csv` | One row per innings, including target and innings-level totals |
| `deliveries.csv` | Canonical ball-by-ball delivery records |

`match_inventory.csv` is an inventory/staging output. It is not a substitute for canonical `match_metadata.csv`.

### 2.3 Development samples

`data/sample/` contains generated local development CSVs used for debugging and integration checks. These files are not canonical datasets and are not intended for model training.

## 3. Processing Workflow

1. **Inventory:** discover source JSON files, inspect match metadata, and create `match_inventory.csv`.
2. **Parsing:** parse match metadata, innings, and delivery records through the canonical parser.
3. **Dataset construction:** select men's T20/IT20 matches from the inventory and build the canonical CSV datasets.
4. **Validation:** check parsing, innings run totals, dataset keys, references, and other integrity constraints.
5. **Data access:** load match-level, innings-level, and delivery-level data through the data-access module.
6. **Development sampling:** create smaller deterministic delivery samples for local development and debugging.

The inventory and canonical datasets are separate outputs. Do not use the inventory file as the downstream analytical delivery dataset.

## 4. Reproducing the Canonical Dataset

Run commands from the repository root, with the project's Python virtual environment activated.

### 4.1 Build the match inventory

```powershell
python -m src.data_pipeline.inventory
```

The inventory stage scans the extracted source JSON files and writes `data/processed/match_inventory.csv`. Resolve reported inventory errors before building the canonical datasets.

### 4.2 Build the canonical datasets

```powershell
python -m src.data_pipeline.build_dataset
```

The builder reads the inventory and source JSON files, uses the canonical parser, validates innings run totals, and writes:

- `data/processed/match_metadata.csv`
- `data/processed/innings.csv`
- `data/processed/deliveries.csv`

The builder is designed to stop rather than silently continue when its required validation checks fail.

### 4.3 Validate the datasets

```powershell
python -m src.data_pipeline.validate_dataset
```

Use the validation report and command output to assess the current dataset. A successful parser/build run and basic CSV integrity checks do not prove that every cricket edge case has been semantically validated. Review `docs/validation_report.md` for the recorded validation scope and results.

## 5. Development Sample Generator

The sample generator is `src/data_pipeline/create_sample.py`. It uses the canonical parser rather than maintaining a separate parser implementation. It validates the full selected match before taking the requested delivery-record sample.

### 5.1 Default sample

```powershell
python -m src.data_pipeline.create_sample
```

The default configuration selects match `1082591` and the first 150 delivery records in parser order. The output is written under `data/sample/`.

### 5.2 Configure the sample size

```powershell
python -m src.data_pipeline.create_sample --sample-size 100
```

`--sample-size` is the number of delivery records selected **per match**, not a count of legal balls. Wides and no-balls can be included in the selected record count without counting as legal deliveries.

The generator rejects a requested sample size that exceeds the available delivery-record count for any selected match.

### 5.3 Select multiple matches

Pass one or more match IDs after `--match-ids`:

```powershell
python -m src.data_pipeline.create_sample --match-ids 1001349 1002157 1003843 --sample-size 100
```

This selects the first 100 delivery records from each match, producing 300 records in total when all three matches contain at least 100 records.

### 5.4 Specify an output path

Use `--output` to specify a custom CSV path:

```powershell
python -m src.data_pipeline.create_sample --match-ids 1082591 --sample-size 100 --output data/sample/test_sample.csv
```

The generator automatically creates the parent directory if it does not already exist.

### 5.5 Sample selection and ordering

- Selection is deterministic: the first N delivery records are selected in canonical parser order for each match.
- The requested sample size applies independently to each match.
- Multiple-match output combines the selected records.
- The sample is a debugging/development convenience, not a statistically representative sample of the full dataset.

### 5.6 Validation performed by the generator

The generator performs checks before writing the sample, including:

- Full-match innings run-total validation.
- Expected delivery-column/schema validation.
- Delivery-key uniqueness and ordering checks.
- Per-delivery run reconciliation.
- Nested-field type and JSON serialization checks.
- Validation that each requested match can supply the requested number of records.

Nested values are represented in CSV as JSON text where applicable. In particular, `extras_details` and `unknown_extra_keys` are already JSON strings in the parser output; they must not be JSON-encoded a second time. `wicket_events` and `fielders_involved` are list-valued parser fields that are serialized for CSV storage.

### 5.7 Super Overs

The generator preserves Super Over deliveries when they are within the selected records. To include all deliveries from a match, set `--sample-size` to at least the total number of delivery records in that match.

Example:

```powershell
python -m src.data_pipeline.create_sample --match-ids 1023647 --sample-size 260
```

The tested match `1023647` contained 260 delivery records, including 14 Super Over deliveries across innings 3 and 4. This is a test case, not a guarantee that every match has the same innings structure.

## 6. Data Access

Downstream Python modules should use the project's data-access layer rather than independently reimplementing CSV loading.

The module is `src/data_pipeline/data_access.py`.

The project has tested `load_match("1082591")` to retrieve a match's metadata, innings, and deliveries. Refer to the current function definitions in `data_access.py` for the supported API and arguments.

## 7. Storage and Git Policy

The following data directories are local source/generated data and are excluded from version control:

- `data/raw/*`
- `data/processed/*`
- `data/sample/*.csv`

The `.gitignore` file retains `.gitkeep` placeholders for the raw and processed directories. Generated sample CSVs are ignored by:

```gitignore
data/sample/*.csv
```

Commit source code, documentation, and reproducibility instructions—not the raw Cricsheet archive or generated canonical/sample CSV datasets.

## 8. Important Limitations

1. Development samples are not representative model-training datasets.
2. First-N selection can overrepresent early innings and does not provide random or stratified coverage.
3. A sample that contains no occurrence of a particular event does not establish that the event is absent from the full match or dataset.
4. Successful parsing, run reconciliation, and key checks do not by themselves prove that every source-data edge case has been handled correctly.
5. Super Over records are retained in the parsed data. Their inclusion or exclusion from a particular analytical feature or PVI calculation must be decided explicitly by the analytical methodology.
6. The current documented scope is men's T20/IT20. Other formats should not be assumed to be supported by the current analytical pipeline.

## 9. Related Documentation

- `docs/data_dictionary.md` — canonical dataset fields and definitions.
- `docs/validation_report.md` — recorded validation checks, results, and known limitations.
- `README.md` — project overview and setup instructions.