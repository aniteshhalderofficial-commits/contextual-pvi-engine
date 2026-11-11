import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]

MATCHES_DIR = (
    PROJECT_ROOT
    / "data"
    / "raw"
    / "cricsheet"
    / "matches"
)

METADATA_FILE = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "match_metadata.csv"
)

OUTPUT_JSON = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "edge_case_inventory.json"
)

OUTPUT_CSV = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "edge_case_inventory.csv"
)

EXAMPLES_PER_CATEGORY = 5


def positive_number(value: Any) -> bool:
    """Return True only when value is a positive numeric value."""

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value > 0
    )


def get_t20_match_ids() -> list[str]:
    """Read and validate men's T20/IT20 match IDs."""

    if not METADATA_FILE.exists():
        raise FileNotFoundError(
            f"Metadata file not found: {METADATA_FILE}"
        )

    match_ids = []

    with METADATA_FILE.open(
        "r",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        reader = csv.DictReader(file)

        required_columns = {
            "match_id",
            "gender",
            "match_type",
        }

        actual_columns = set(reader.fieldnames or [])
        missing_columns = required_columns - actual_columns

        if missing_columns:
            raise ValueError(
                "Metadata is missing required columns: "
                + ", ".join(sorted(missing_columns))
            )

        for row_number, row in enumerate(reader, start=2):

            match_id = (row.get("match_id") or "").strip()
            gender = (row.get("gender") or "").strip().lower()
            match_type = (row.get("match_type") or "").strip().upper()

            if not match_id:
                raise ValueError(
                    f"Empty match_id in metadata row {row_number}"
                )

            if gender == "male" and match_type in {"T20", "IT20"}:
                match_ids.append(match_id)

    if len(match_ids) != len(set(match_ids)):
        raise ValueError(
            "Duplicate match IDs found in match_metadata.csv"
        )

    return sorted(match_ids)


def add_event(
    events: list[dict],
    category: str,
    match_id: str,
    innings_number: int | None = None,
    over_number: int | None = None,
    delivery_number: int | None = None,
    detail: str = "",
    value: Any = None,
) -> None:
    """Record one occurrence of an edge case."""

    events.append({
        "category": category,
        "match_id": match_id,
        "innings_number": innings_number,
        "over_number": over_number,
        "delivery_number": delivery_number,
        "detail": detail,
        "value": value,
    })


def scan_match(
    match_id: str,
    data: dict,
    events: list[dict],
) -> None:
    """Inspect one raw Cricsheet match and record edge cases."""

    info = data.get("info") or {}
    outcome = info.get("outcome") or {}

    # Match-level D/L result method.
    if outcome.get("method") == "D/L":
        add_event(
            events,
            "dls_result",
            match_id,
            detail="Outcome method is D/L",
        )

    innings_list = data.get("innings") or []

    if not isinstance(innings_list, list):
        raise ValueError("innings must be a list")

    for innings_number, innings in enumerate(innings_list, start=1):

        if not isinstance(innings, dict):
            raise ValueError(
                f"Innings {innings_number} is not an object"
            )

        # Super Over innings.
        if innings.get("super_over") is True:
            add_event(
                events,
                "super_over_innings",
                match_id,
                innings_number=innings_number,
                detail="Innings marked as Super Over",
            )

        # Revised/explicit target information.
        target = innings.get("target")

        if isinstance(target, dict):
            add_event(
                events,
                "innings_target",
                match_id,
                innings_number=innings_number,
                detail="Innings contains target information",
                value=json.dumps(
                    target,
                    sort_keys=True,
                    ensure_ascii=False,
                ),
            )

        elif target is not None:
            raise ValueError(
                f"Innings {innings_number}: target is not an object"
            )

        overs = innings.get("overs") or []

        if not isinstance(overs, list):
            raise ValueError(
                f"Innings {innings_number}: overs must be a list"
            )

        for over in overs:

            if not isinstance(over, dict):
                raise ValueError(
                    f"Innings {innings_number}: invalid over object"
                )

            over_number = over.get("over")

            deliveries = over.get("deliveries") or []

            if not isinstance(deliveries, list):
                raise ValueError(
                    f"Innings {innings_number}, over {over_number}: "
                    "deliveries must be a list"
                )

            for delivery_number, delivery in enumerate(
                deliveries,
                start=1,
            ):

                if not isinstance(delivery, dict):
                    raise ValueError(
                        f"Invalid delivery in innings {innings_number}, "
                        f"over {over_number}, delivery {delivery_number}"
                    )

                extras = delivery.get("extras") or {}
                runs = delivery.get("runs") or {}
                wickets = delivery.get("wickets") or []

                if not isinstance(extras, dict):
                    raise ValueError("Delivery extras must be an object")

                if not isinstance(runs, dict):
                    raise ValueError("Delivery runs must be an object")

                if not isinstance(wickets, list):
                    raise ValueError("Delivery wickets must be a list")

                location = {
                    "innings_number": innings_number,
                    "over_number": over_number,
                    "delivery_number": delivery_number,
                }

                # Positive penalty extras.
                penalty = extras.get("penalty", 0)

                if positive_number(penalty):
                    add_event(
                        events,
                        "penalty",
                        match_id,
                        **location,
                        detail="Positive penalty extras",
                        value=penalty,
                    )

                # Non-boundary runs.
                if runs.get("non_boundary") is True:
                    add_event(
                        events,
                        "non_boundary",
                        match_id,
                        **location,
                        detail="Delivery marked as non-boundary",
                    )

                # Multiple wicket events on one delivery.
                if len(wickets) > 1:
                    add_event(
                        events,
                        "multiple_wickets",
                        match_id,
                        **location,
                        detail="More than one wicket event on one delivery",
                        value=len(wickets),
                    )

                # Positive wides.
                wides = extras.get("wides", 0)

                if positive_number(wides):
                    add_event(
                        events,
                        "wide",
                        match_id,
                        **location,
                        detail="Positive wides extras",
                        value=wides,
                    )

                # Positive no-balls.
                noballs = extras.get("noballs", 0)

                if positive_number(noballs):
                    add_event(
                        events,
                        "no_ball",
                        match_id,
                        **location,
                        detail="Positive no-ball extras",
                        value=noballs,
                    )


def build_summary(
    match_ids: list[str],
    scanned_matches: int,
    missing_files: list[str],
    malformed_files: list[dict],
    events: list[dict],
) -> dict:
    """Build deterministic event counts and representative examples."""

    counts = defaultdict(int)
    examples = defaultdict(list)

    for event in events:
        category = event["category"]
        counts[category] += 1

        if len(examples[category]) < EXAMPLES_PER_CATEGORY:
            examples[category].append(event)

    categories = [
        "super_over_innings",
        "dls_result",
        "innings_target",
        "penalty",
        "non_boundary",
        "multiple_wickets",
        "no_ball",
        "wide",
    ]

    return {
        "scope": "Men's T20/IT20",
        "metadata_matches": len(match_ids),
        "matches_scanned": scanned_matches,
        "missing_files": len(missing_files),
        "malformed_files": len(malformed_files),
        "total_event_occurrences": len(events),
        "event_counts": {
            category: counts[category]
            for category in categories
        },
        "representative_examples": {
            category: examples[category]
            for category in categories
        },
        "missing_match_ids": sorted(missing_files),
        "malformed_match_files": sorted(
            malformed_files,
            key=lambda item: item["match_id"],
        ),
    }


def write_outputs(
    summary: dict,
    events: list[dict],
) -> None:
    """Write JSON summary and CSV event inventory."""

    OUTPUT_JSON.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with OUTPUT_JSON.open(
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            summary,
            file,
            indent=4,
            ensure_ascii=False,
        )

    csv_columns = [
        "category",
        "match_id",
        "innings_number",
        "over_number",
        "delivery_number",
        "detail",
        "value",
    ]

    with OUTPUT_CSV.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=csv_columns,
        )

        writer.writeheader()
        writer.writerows(events)


def main() -> None:

    match_ids = get_t20_match_ids()

    print(f"Men's T20/IT20 matches in metadata: {len(match_ids)}")

    events = []
    missing_files = []
    malformed_files = []
    scanned_matches = 0

    for index, match_id in enumerate(match_ids, start=1):

        file_path = MATCHES_DIR / f"{match_id}.json"

        if not file_path.is_file():
            missing_files.append(match_id)
            continue

        try:
            with file_path.open(
                "r",
                encoding="utf-8",
            ) as file:
                data = json.load(file)

            if not isinstance(data, dict):
                raise ValueError("Root JSON value must be an object")

            match_events = []
            scan_match(match_id, data, match_events)

            events.extend(match_events)
            scanned_matches += 1

        except (OSError, json.JSONDecodeError, ValueError, TypeError) as error:
            malformed_files.append({
                "match_id": match_id,
                "error": str(error),
            })

        if index % 500 == 0:
            print(f"Checked {index}/{len(match_ids)} metadata matches")

    # Events are already generated in sorted match and source order.
    summary = build_summary(
        match_ids,
        scanned_matches,
        missing_files,
        malformed_files,
        events,
    )

    write_outputs(summary, events)

    print("\n========== EDGE CASE SCAN ==========")
    print(f"Metadata matches: {summary['metadata_matches']}")
    print(f"Successfully scanned: {summary['matches_scanned']}")
    print(f"Missing raw files: {summary['missing_files']}")
    print(f"Malformed files: {summary['malformed_files']}")
    print(f"Total event occurrences: {summary['total_event_occurrences']}")

    print("\nEvent occurrence counts:")

    for category, count in summary["event_counts"].items():
        print(f"{category}: {count}")

    print("\nRepresentative examples:")

    for category, examples in summary["representative_examples"].items():
        print(f"{category}:")
        for example in examples:
            print(f"  {example}")

    print("\nOutput files:")
    print(OUTPUT_JSON)
    print(OUTPUT_CSV)

    if missing_files or malformed_files:
        print("\nSCAN STATUS: INCOMPLETE — inspect missing/malformed files.")
    else:
        print("\nSCAN STATUS: COMPLETE")


if __name__ == "__main__":
    main()