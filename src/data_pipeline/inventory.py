"""Build the staging match inventory from extracted Cricsheet JSON files.

The inventory is deliberately separate from the canonical match_metadata.csv
written by build_dataset.py.
"""

import csv
import json
import logging
import os
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MATCHES_DIR = PROJECT_ROOT / "data" / "raw" / "cricsheet" / "matches"
OUTPUT_DIR = PROJECT_ROOT / "data" / "processed"

# Staging index; never overwrite the canonical match_metadata.csv.
OUTPUT_FILE = OUTPUT_DIR / "match_inventory.csv"
ERROR_FILE = OUTPUT_DIR / "inventory_errors.csv"

FIELDNAMES = [
    "match_id",
    "gender",
    "match_type",
    "team_type",
    "competition",
    "season",
    "date",
    "team_1",
    "team_2",
    "venue",
    "city",
    "winner",
    "toss_winner",
    "toss_decision",
]
ERROR_FIELDNAMES = ["file_name", "error"]


def _write_csv_atomically(
    output_path: Path,
    fieldnames: list[str],
    rows: list[dict[str, Any]],
) -> None:
    """Write one CSV via a temporary file in the destination directory."""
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
                fieldnames=fieldnames,
                extrasaction="raise",
            )
            writer.writeheader()
            writer.writerows(rows)

        os.replace(temp_path, output_path)
    except Exception:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise


def _extract_inventory_row(file_path: Path) -> dict[str, Any]:
    """Read one Cricsheet JSON file and extract staging metadata."""
    with file_path.open("r", encoding="utf-8") as json_file:
        data = json.load(json_file)

    if not isinstance(data, dict):
        raise ValueError("JSON root must be an object")

    info = data.get("info")
    if not isinstance(info, dict):
        raise ValueError("Missing or invalid 'info' object")

    teams = info.get("teams", [])
    if (
        not isinstance(teams, list)
        or len(teams) != 2
        or not all(isinstance(team, str) and team.strip() for team in teams)
    ):
        found = len(teams) if isinstance(teams, list) else "non-list"
        raise ValueError(f"Expected exactly two non-empty team names; found {found}")

    dates = info.get("dates", [])
    if not isinstance(dates, list):
        raise ValueError("'info.dates' must be a list")

    event = info.get("event") or {}
    outcome = info.get("outcome") or {}
    toss = info.get("toss") or {}

    if not isinstance(event, dict):
        raise ValueError("'info.event' must be an object when provided")
    if not isinstance(outcome, dict):
        raise ValueError("'info.outcome' must be an object when provided")
    if not isinstance(toss, dict):
        raise ValueError("'info.toss' must be an object when provided")

    return {
        "match_id": file_path.stem,
        "gender": info.get("gender"),
        "match_type": info.get("match_type"),
        "team_type": info.get("team_type"),
        "competition": event.get("name"),
        "season": info.get("season"),
        "date": dates[0] if dates else None,
        "team_1": teams[0],
        "team_2": teams[1],
        "venue": info.get("venue"),
        "city": info.get("city"),
        "winner": outcome.get("winner"),
        "toss_winner": toss.get("winner"),
        "toss_decision": toss.get("decision"),
    }


def main() -> None:
    """Create a complete staging inventory; preserve the old one on failure."""
    if not MATCHES_DIR.is_dir():
        raise FileNotFoundError(
            f"Cricsheet JSON directory was not found: {MATCHES_DIR}\n"
            "Extract the Cricsheet archive into data/raw/cricsheet/matches/."
        )

    files = sorted(
        MATCHES_DIR.glob("*.json"),
        key=lambda path: path.name.lower(),
    )
    if not files:
        raise FileNotFoundError(f"No .json match files found in: {MATCHES_DIR}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    logging.info("JSON files found: %d", len(files))

    rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    seen_match_ids: set[str] = set()
    match_type_counts: Counter[str] = Counter()
    men_t20_count = 0

    for index, file_path in enumerate(files, start=1):
        match_id = file_path.stem

        if match_id in seen_match_ids:
            errors.append({
                "file_name": file_path.name,
                "error": f"Duplicate match ID: {match_id}",
            })
            continue
        seen_match_ids.add(match_id)

        try:
            row = _extract_inventory_row(file_path)
            rows.append(row)

            match_type = row["match_type"] or "Unknown"
            match_type_counts[str(match_type)] += 1
            if row["gender"] == "male" and row["match_type"] in {"T20", "IT20"}:
                men_t20_count += 1

        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            errors.append({
                "file_name": file_path.name,
                "error": f"{type(exc).__name__}: {exc}",
            })

        if index % 1000 == 0 or index == len(files):
            logging.info("Scanned %d/%d files", index, len(files))

    # Always refresh the error report. A non-empty report blocks inventory
    # replacement, so a partial inventory cannot masquerade as complete.
    _write_csv_atomically(ERROR_FILE, ERROR_FIELDNAMES, errors)

    if errors:
        raise RuntimeError(
            f"Inventory rejected {len(errors)} file(s). "
            f"The previous inventory was preserved. See: {ERROR_FILE}"
        )
    if len(rows) != len(files):
        raise RuntimeError(
            f"Inventory completeness check failed: {len(rows)} valid rows "
            f"for {len(files)} source files. Existing inventory was preserved."
        )
    if not rows:
        raise RuntimeError(
            "No valid match records were found. Existing inventory was preserved."
        )

    _write_csv_atomically(OUTPUT_FILE, FIELDNAMES, rows)

    logging.info("Inventory complete")
    logging.info("Files discovered: %d", len(files))
    logging.info("Valid records: %d", len(rows))
    logging.info("Rejected files: %d", len(errors))
    logging.info("Men's T20/IT20 matches: %d", men_t20_count)
    logging.info("Inventory CSV: %s", OUTPUT_FILE)
    logging.info("Error report: %s", ERROR_FILE)
    logging.info("Match type counts:")
    for match_type, count in match_type_counts.most_common():
        logging.info("  %s: %d", match_type, count)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s: %(message)s",
    )
    main()