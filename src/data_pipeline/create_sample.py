"""Generate deterministic development samples using the canonical Cricsheet parser.

The parser stores extras_details and unknown_extra_keys as JSON text; this
module validates their decoded types and preserves the original JSON text in CSV.

This script creates delivery-record samples for development/debugging only.
The sample is not intended to be representative training data.

Examples (run from the project root):
    python -m src.data_pipeline.create_sample
    python -m src.data_pipeline.create_sample --sample-size 150
    python -m src.data_pipeline.create_sample --match-ids 1082591 1234567
    python -m src.data_pipeline.create_sample --match-ids 1082591 1234567 --sample-size 100
    python -m src.data_pipeline.create_sample --match-ids 1082591 --output data/sample/custom.csv

`--sample-size` means delivery records PER MATCH, not legal balls.
For multiple match IDs, output contains up to sample-size records from each
match, in the supplied match-ID order and in the parser's original delivery
order. No random sampling is performed.
"""

import argparse
import csv
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from .parser import (
    load_match,
    parse_deliveries,
    validate_innings_totals,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MATCHES_DIR = PROJECT_ROOT / "data" / "raw" / "cricsheet" / "matches"
OUTPUT_DIR = PROJECT_ROOT / "data" / "sample"

DEFAULT_MATCH_IDS = ["1082591"]
DEFAULT_SAMPLE_SIZE = 150

# Keep this aligned with the canonical 30-column delivery schema produced
# by src.data_pipeline.parser.parse_deliveries().
COLUMNS = [
    "match_id",
    "innings_number",
    "over_number",
    "ball_number",
    "delivery_id",
    "batting_team",
    "bowling_team",
    "batter",
    "bowler",
    "non_striker",
    "runs_batter",
    "runs_extras",
    "runs_total",
    "runs_non_boundary",
    "is_legal_delivery",
    "extra_wides",
    "extra_noballs",
    "extra_byes",
    "extra_legbyes",
    "extra_penalty",
    "extra_other",
    "extras_details",
    "unknown_extra_keys",
    "is_wicket",
    "wicket_event_count",
    "wickets_lost",
    "unclassified_wicket_events",
    "wicket_events",
    "fielders_involved",
    "is_super_over",
]

CANONICAL_KEY = (
    "match_id",
    "innings_number",
    "over_number",
    "ball_number",
)

JSON_COLUMNS = {
    "extras_details",
    "unknown_extra_keys",
    "wicket_events",
    "fielders_involved",
}


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Create a deterministic development sample using the canonical "
            "Cricsheet delivery parser."
        )
    )
    parser.add_argument(
        "--match-ids",
        nargs="+",
        default=DEFAULT_MATCH_IDS,
        help=(
            "One or more Cricsheet match IDs. Defaults to 1082591. "
            "The supplied order is preserved."
        ),
    )
    parser.add_argument(
        "--sample-size",
        type=int,
        default=DEFAULT_SAMPLE_SIZE,
        help=(
            "Number of delivery records to take from EACH match "
            "(not legal balls). Default: 150."
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=(
            "Optional output CSV path. Relative paths are resolved from "
            "the project root. Default: data/sample/deliveries_sample_<ids>.csv."
        ),
    )
    return parser.parse_args()


def _validate_match_id(match_id: str) -> str:
    """Reject path-like IDs so a supplied ID cannot escape MATCHES_DIR."""
    value = str(match_id).strip()
    if not value or Path(value).name != value or value in {".", ".."}:
        raise ValueError(f"Invalid match ID: {match_id!r}")
    if not value.isdigit():
        raise ValueError(
            f"Invalid Cricsheet match ID {match_id!r}; expected digits only."
        )
    return value


def _load_and_parse_match(match_id: str) -> list[dict[str, Any]]:
    """Load and parse a match through the canonical parser only."""
    match_file = MATCHES_DIR / f"{match_id}.json"
    if not match_file.is_file():
        raise FileNotFoundError(
            f"Match {match_id} was not found: {match_file}"
        )

    data = load_match(match_file)
    records = parse_deliveries(data, match_id)

    if not records:
        raise ValueError(f"Match {match_id} produced no delivery records.")

    # Validate the complete match before taking a truncated sample. Comparing
    # innings totals against a truncated sample would be invalid.
    validation_results = validate_innings_totals(data, records)
    mismatches = [
        result for result in validation_results
        if not result.get("runs_match", False)
    ]
    if mismatches:
        raise ValueError(
            f"Match {match_id} failed innings run reconciliation: {mismatches}"
        )

    return records


def _validate_records(
    records: list[dict[str, Any]],
    match_id: str,
) -> None:
    """Validate schema, canonical ordering, keys, runs and nested values."""
    if not records:
        raise ValueError(f"Sample for match {match_id} is empty.")

    expected_columns = set(COLUMNS)
    for index, record in enumerate(records):
        actual_columns = set(record)
        if actual_columns != expected_columns:
            missing = sorted(expected_columns - actual_columns)
            extra = sorted(actual_columns - expected_columns)
            raise ValueError(
                f"Schema mismatch in {match_id}, record {index}: "
                f"missing={missing}, extra={extra}"
            )

        if str(record["match_id"]) != match_id:
            raise ValueError(
                f"Unexpected match_id in {match_id}, record {index}: "
                f"{record['match_id']!r}"
            )

        for field in (
            "innings_number",
            "over_number",
            "ball_number",
            "runs_batter",
            "runs_extras",
            "runs_total",
        ):
            if record[field] is None:
                raise ValueError(
                    f"Null {field} in match {match_id}, record {index}."
                )

        if (
            record["runs_batter"] + record["runs_extras"]
            != record["runs_total"]
        ):
            raise ValueError(
                f"Run reconciliation failed in {match_id}, record {index}: "
                f"{record['runs_batter']} + {record['runs_extras']} "
                f"!= {record['runs_total']}."
            )

        # The canonical parser currently returns extras_details and
        # unknown_extra_keys as JSON-encoded strings, while wicket_events and
        # fielders_involved are Python lists. Validate the decoded JSON type
        # without changing the parser's established output contract.
        expected_json_types = {
            "extras_details": dict,
            "unknown_extra_keys": list,
            "wicket_events": list,
            "fielders_involved": list,
        }
        for field, expected_type in expected_json_types.items():
            value = record[field]
            if value is None:
                raise ValueError(
                    f"{field} must contain a JSON {expected_type.__name__} "
                    f"in {match_id}, record {index}; got null."
                )

            if isinstance(value, str):
                try:
                    decoded_value = json.loads(value)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"{field} contains invalid JSON in {match_id}, "
                        f"record {index}: {value!r}"
                    ) from exc
            else:
                decoded_value = value

            if not isinstance(decoded_value, expected_type):
                raise ValueError(
                    f"{field} must decode to {expected_type.__name__} "
                    f"in {match_id}, record {index}; got "
                    f"{type(decoded_value).__name__}."
                )

    keys = [tuple(record[column] for column in CANONICAL_KEY) for record in records]
    if len(keys) != len(set(keys)):
        raise ValueError(f"Duplicate canonical delivery key in match {match_id}.")

    # The canonical parser emits source order. Verify that the selected
    # records retain that order; do not sort or renumber deliveries here.
    if keys != sorted(keys):
        raise ValueError(
            f"Delivery records for match {match_id} are not in canonical "
            "innings/over/ball order."
        )


def _serialize_value(value: Any, column: str) -> Any:
    """Serialize nested values without double-encoding existing JSON text."""
    if column in JSON_COLUMNS and isinstance(value, str):
        # Parser output may already be JSON text. Validate it, then preserve it
        # verbatim so '{}' does not become the JSON string "\"{}\"".
        try:
            json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Cannot write invalid JSON in column {column}: {value!r}"
            ) from exc
        return value

    if isinstance(value, (dict, list, tuple)):
        return json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
        )
    return value


def _resolve_output_path(
    requested_path: Path | None,
    match_ids: list[str],
    sample_size: int,
) -> Path:
    if requested_path is not None:
        path = requested_path
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        if path.suffix.lower() != ".csv":
            raise ValueError("Output path must have a .csv extension.")
        return path

    if len(match_ids) == 1:
        filename = f"deliveries_sample_{match_ids[0]}.csv"
    else:
        id_label = "_".join(match_ids)
        filename = f"deliveries_sample_{id_label}_{sample_size}_per_match.csv"
    return OUTPUT_DIR / filename


def _write_csv_atomically(
    output_path: Path,
    records: list[dict[str, Any]],
) -> None:
    """Write the sample to a temporary file and atomically replace the target."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            newline="",
            encoding="utf-8",
            dir=output_path.parent,
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            writer = csv.DictWriter(
                temp_file,
                fieldnames=COLUMNS,
                extrasaction="raise",
            )
            writer.writeheader()
            for record in records:
                writer.writerow({
                    column: _serialize_value(record[column], column)
                    for column in COLUMNS
                })

        os.replace(temp_path, output_path)
    except Exception:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise


def main() -> None:
    args = _parse_args()

    if args.sample_size <= 0:
        raise ValueError("--sample-size must be a positive integer.")

    match_ids = [_validate_match_id(value) for value in args.match_ids]
    if len(match_ids) != len(set(match_ids)):
        raise ValueError("--match-ids contains duplicate match IDs.")

    sample_records: list[dict[str, Any]] = []
    per_match_counts: dict[str, int] = {}

    for match_id in match_ids:
        print(f"Loading match {match_id}...")
        all_records = _load_and_parse_match(match_id)
        print(f"  Total delivery records available: {len(all_records):,}")

        if len(all_records) < args.sample_size:
            raise ValueError(
                f"Match {match_id} contains {len(all_records)} delivery "
                f"records, fewer than requested {args.sample_size}. "
                "Reduce --sample-size or choose another match."
            )

        # Deterministic prefix of parser order. These are delivery records,
        # including wides/no-balls; they are not necessarily legal balls.
        selected = all_records[:args.sample_size]
        _validate_records(selected, match_id)

        sample_records.extend(selected)
        per_match_counts[match_id] = len(selected)

    output_path = _resolve_output_path(
        args.output,
        match_ids,
        args.sample_size,
    )
    _write_csv_atomically(output_path, sample_records)

    extras_count = sum(
        1 for record in sample_records if record["runs_extras"] > 0
    )
    wicket_delivery_count = sum(
        1 for record in sample_records if record["is_wicket"]
    )
    legal_delivery_count = sum(
        1 for record in sample_records if record["is_legal_delivery"]
    )

    print("\n" + "=" * 60)
    print("DEVELOPMENT SAMPLE CREATED")
    print("=" * 60)
    print("Match IDs:", ", ".join(match_ids))
    print("Selection: first N delivery records per match, parser order")
    print("Records per match:", args.sample_size)
    print("Total sample records:", f"{len(sample_records):,}")
    print("Legal deliveries within sample:", f"{legal_delivery_count:,}")
    print("Deliveries containing extras:", f"{extras_count:,}")
    print("Deliveries containing wicket events:", f"{wicket_delivery_count:,}")
    print("Output:", output_path)
    print(
        "Purpose: development/debugging only; not representative "
        "model-training data."
    )


if __name__ == "__main__":
    main()