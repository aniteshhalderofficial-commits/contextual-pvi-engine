"""Build canonical Cricsheet match, innings, and delivery CSV datasets."""

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from .parser import (
    load_match,
    parse_match_metadata,
    parse_innings,
    parse_deliveries,
    validate_innings_totals,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MATCHES_DIR = PROJECT_ROOT / "data" / "raw" / "cricsheet" / "matches"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

INVENTORY_FILE = PROCESSED_DIR / "match_inventory.csv"
INVENTORY_ERRORS_FILE = PROCESSED_DIR / "inventory_errors.csv"

MATCH_METADATA_FILE = PROCESSED_DIR / "match_metadata.csv"
INNINGS_FILE = PROCESSED_DIR / "innings.csv"
DELIVERIES_FILE = PROCESSED_DIR / "deliveries.csv"

EXPECTED_INVENTORY_COLUMNS = {
    "match_id",
    "gender",
    "match_type",
}
DELIVERY_KEY_COLUMNS = [
    "match_id",
    "innings_number",
    "over_number",
    "ball_number",
]


def _read_inventory() -> pd.DataFrame:
    """Load and validate the staging inventory before parsing any matches."""
    if not INVENTORY_FILE.is_file():
        raise FileNotFoundError(
            f"Staging inventory not found: {INVENTORY_FILE}\n"
            "Run: python -m src.data_pipeline.inventory"
        )

    if INVENTORY_ERRORS_FILE.is_file():
        errors_df = pd.read_csv(INVENTORY_ERRORS_FILE)
        if not errors_df.empty:
            raise RuntimeError(
                f"Inventory error report contains {len(errors_df)} rejected "
                "file(s). Resolve these before building canonical datasets."
            )

    inventory = pd.read_csv(INVENTORY_FILE, low_memory=False)
    missing_columns = EXPECTED_INVENTORY_COLUMNS - set(inventory.columns)
    if missing_columns:
        raise ValueError(
            "Inventory is missing required columns: "
            + ", ".join(sorted(missing_columns))
        )

    if inventory["match_id"].isna().any():
        raise ValueError("Inventory contains null match_id values.")

    inventory["match_id"] = inventory["match_id"].astype(str)
    if inventory["match_id"].duplicated().any():
        duplicates = inventory.loc[
            inventory["match_id"].duplicated(keep=False), "match_id"
        ].head(10).tolist()
        raise ValueError(f"Inventory contains duplicate match IDs: {duplicates}")

    eligible = inventory[
        (inventory["gender"] == "male")
        & (inventory["match_type"].isin(["T20", "IT20"]))
    ].copy()

    if eligible.empty:
        raise ValueError("Inventory contains no eligible men's T20/IT20 matches.")

    return eligible.reset_index(drop=True)


def _json_safe_value(value: Any) -> Any:
    """Serialize nested values while leaving scalar values unchanged."""
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return value


def _serialize_nested_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Convert nested Python objects to JSON strings for portable CSV storage."""
    for column in frame.columns:
        if frame[column].map(
            lambda value: isinstance(value, (dict, list, tuple))
        ).any():
            frame[column] = frame[column].map(_json_safe_value)
    return frame


def _validate_match_records(
    match_records: list[dict[str, Any]],
    innings_records: list[dict[str, Any]],
    delivery_records: list[dict[str, Any]],
    expected_match_ids: list[str],
) -> None:
    """Run cross-table completeness and canonical-key checks before writing."""
    actual_match_ids = [str(row["match_id"]) for row in match_records]
    if len(actual_match_ids) != len(set(actual_match_ids)):
        raise ValueError("Canonical match metadata contains duplicate match IDs.")

    expected_set = set(expected_match_ids)
    actual_set = set(actual_match_ids)
    if actual_set != expected_set:
        missing = sorted(expected_set - actual_set)[:10]
        unexpected = sorted(actual_set - expected_set)[:10]
        raise ValueError(
            "Canonical match coverage does not match the inventory. "
            f"Missing examples: {missing}; unexpected examples: {unexpected}"
        )

    if not innings_records:
        raise ValueError("No innings records were produced.")
    if not delivery_records:
        raise ValueError("No delivery records were produced.")

    delivery_df = pd.DataFrame(delivery_records)
    missing_key_columns = set(DELIVERY_KEY_COLUMNS) - set(delivery_df.columns)
    if missing_key_columns:
        raise ValueError(
            "Delivery records are missing canonical key columns: "
            + ", ".join(sorted(missing_key_columns))
        )

    duplicate_mask = delivery_df.duplicated(
        subset=DELIVERY_KEY_COLUMNS,
        keep=False,
    )
    if duplicate_mask.any():
        examples = delivery_df.loc[
            duplicate_mask, DELIVERY_KEY_COLUMNS
        ].head(10).to_dict("records")
        raise ValueError(
            f"Duplicate canonical delivery keys detected. Examples: {examples}"
        )

    innings_df = pd.DataFrame(innings_records)
    innings_key_columns = ["match_id", "innings_number"]
    missing_innings_keys = set(innings_key_columns) - set(innings_df.columns)
    if missing_innings_keys:
        raise ValueError(
            "Innings records are missing key columns: "
            + ", ".join(sorted(missing_innings_keys))
        )
    if innings_df.duplicated(subset=innings_key_columns).any():
        examples = innings_df.loc[
            innings_df.duplicated(subset=innings_key_columns, keep=False),
            innings_key_columns,
        ].head(10).to_dict("records")
        raise ValueError(f"Duplicate match/innings keys detected: {examples}")


def _stage_csv(frame: pd.DataFrame, destination: Path) -> Path:
    """Write a CSV to a temporary sibling file and return its path."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        newline="",
        encoding="utf-8",
        dir=destination.parent,
        suffix=".tmp",
        delete=False,
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            frame.to_csv(handle, index=False)
        return temp_path
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _commit_staged_csvs(staged: list[tuple[Path, Path]]) -> None:
    """Replace outputs only after all new CSV files have been staged.

    Each replacement is atomic on the same filesystem. This is not a
    filesystem-wide transaction across all three files.
    """
    for temp_path, destination in staged:
        os.replace(temp_path, destination)


def build_datasets() -> None:
    """Build all canonical datasets; abort before output replacement on errors."""
    if not MATCHES_DIR.is_dir():
        raise FileNotFoundError(f"Cricsheet matches directory not found: {MATCHES_DIR}")

    inventory = _read_inventory()
    match_ids = inventory["match_id"].tolist()
    expected_match_ids = list(match_ids)

    logging.info(
        "Building canonical datasets for %d men's T20/IT20 matches.",
        len(match_ids),
    )

    match_records: list[dict[str, Any]] = []
    innings_records: list[dict[str, Any]] = []
    delivery_records: list[dict[str, Any]] = []
    failures: list[tuple[str, str]] = []
    total_innings_validated = 0

    for index, match_id in enumerate(match_ids, start=1):
        match_file = MATCHES_DIR / f"{match_id}.json"
        try:
            if not match_file.is_file():
                raise FileNotFoundError(f"Raw match file not found: {match_file}")

            data = load_match(match_file)
            info = data.get("info", {})
            if (
                info.get("gender") != "male"
                or info.get("match_type") not in {"T20", "IT20"}
            ):
                raise ValueError("Inventory entry is not a men's T20/IT20 match.")

            metadata = parse_match_metadata(data, match_id)
            parsed_innings = parse_innings(data, match_id)
            parsed_deliveries = parse_deliveries(data, match_id)

            validation_results = validate_innings_totals(data, parsed_deliveries)
            if len(validation_results) != len(parsed_innings):
                raise ValueError(
                    "Innings validation count mismatch: "
                    f"parsed={len(parsed_innings)}, "
                    f"validated={len(validation_results)}"
                )

            mismatches = [
                result for result in validation_results
                if not result.get("runs_match", False)
            ]
            if mismatches:
                raise ValueError(f"Innings run-total mismatch: {mismatches}")

            match_records.append(metadata)
            innings_records.extend(parsed_innings)
            delivery_records.extend(parsed_deliveries)
            total_innings_validated += len(validation_results)

        except Exception as exc:
            failures.append((match_id, f"{type(exc).__name__}: {exc}"))

        if index % 100 == 0 or index == len(match_ids):
            logging.info("Processed %d/%d matches.", index, len(match_ids))

    if failures:
        examples = "\n".join(
            f"  {match_id}: {message}"
            for match_id, message in failures[:20]
        )
        raise RuntimeError(
            f"Dataset build aborted: {len(failures)} of {len(match_ids)} "
            f"matches failed. No canonical CSVs were replaced.\n"
            f"First {min(20, len(failures))} failures:\n{examples}"
        )

    _validate_match_records(
        match_records,
        innings_records,
        delivery_records,
        expected_match_ids,
    )

    match_df = _serialize_nested_columns(pd.DataFrame(match_records))
    innings_df = _serialize_nested_columns(pd.DataFrame(innings_records))
    delivery_df = _serialize_nested_columns(pd.DataFrame(delivery_records))

    outputs = [
        (match_df, MATCH_METADATA_FILE),
        (innings_df, INNINGS_FILE),
        (delivery_df, DELIVERIES_FILE),
    ]
    staged: list[tuple[Path, Path]] = []

    try:
        # Stage every output first. Existing canonical files remain untouched
        # if parsing, validation, or any staging write fails.
        for frame, destination in outputs:
            temp_path = _stage_csv(frame, destination)
            staged.append((temp_path, destination))

        _commit_staged_csvs(staged)
    except Exception:
        for temp_path, _ in staged:
            temp_path.unlink(missing_ok=True)
        raise

    logging.info("=" * 60)
    logging.info("CANONICAL DATASET BUILD COMPLETE")
    logging.info("=" * 60)
    logging.info("Matches: %s", f"{len(match_df):,}")
    logging.info("Innings: %s", f"{len(innings_df):,}")
    logging.info("Deliveries: %s", f"{len(delivery_df):,}")
    logging.info("Innings run-total checks passed: %s", f"{total_innings_validated:,}")
    logging.info("Output files:")
    for _, destination in outputs:
        logging.info("  %s", destination)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s: %(message)s",
    )
    build_datasets()