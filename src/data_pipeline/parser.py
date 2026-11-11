"""Cricsheet JSON parser for the Contextual PVI Engine.

This module preserves source events and exposes a stable, validated tabular
representation. It does not calculate PVI, win probability, WPA, or decide
which innings should be excluded from analysis.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any


LOGGER = logging.getLogger(__name__)

# Cricsheet dismissal kinds that represent a batter being dismissed.
# "retired hurt" is an event, but not a wicket lost.
DISMISSAL_KINDS = {
    "bowled",
    "caught",
    "caught and bowled",
    "lbw",
    "stumped",
    "run out",
    "hit wicket",
    "obstructing the field",
    "hit the ball twice",
    "handled the ball",
    "timed out",
    "retired out",
}

NON_DISMISSAL_KINDS = {
    "retired hurt",
    "retired not out",
}

KNOWN_EXTRA_KEYS = {
    "wides",
    "noballs",
    "byes",
    "legbyes",
    "penalty",
}


class CricsheetParseError(ValueError):
    """Raised when a Cricsheet match cannot be parsed safely."""


def _context(match_id: str, innings_number: int | None = None,
             over_number: int | None = None,
             ball_number: int | None = None) -> str:
    parts = [f"match_id={match_id}"]
    if innings_number is not None:
        parts.append(f"innings={innings_number}")
    if over_number is not None:
        parts.append(f"over={over_number}")
    if ball_number is not None:
        parts.append(f"ball={ball_number}")
    return ", ".join(parts)


def _require_mapping(value: Any, field: str, context: str) -> dict:
    if not isinstance(value, dict):
        raise CricsheetParseError(
            f"Expected '{field}' to be an object ({context}); "
            f"received {type(value).__name__}."
        )
    return value


def _require_list(value: Any, field: str, context: str) -> list:
    if not isinstance(value, list):
        raise CricsheetParseError(
            f"Expected '{field}' to be an array ({context}); "
            f"received {type(value).__name__}."
        )
    return value


def _numeric(value: Any, field: str, context: str,
             default: int | None = None) -> int | float:
    if value is None and default is not None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CricsheetParseError(
            f"Expected numeric '{field}' ({context}); got {value!r}."
        )
    return value


def _json_text(value: Any) -> str:
    """Serialize nested source data safely for CSV output."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _get_teams(data: dict, match_id: str) -> list[str]:
    context = _context(match_id)
    info = _require_mapping(data.get("info"), "info", context)
    teams = _require_list(info.get("teams"), "info.teams", context)

    if len(teams) != 2:
        raise CricsheetParseError(
            f"Expected exactly two teams for the current match scope "
            f"({context}); found {len(teams)}."
        )
    if any(not isinstance(team, str) or not team.strip() for team in teams):
        raise CricsheetParseError(
            f"Team names must be non-empty strings ({context})."
        )
    if teams[0] == teams[1]:
        raise CricsheetParseError(f"Duplicate team names ({context}).")
    return teams


def _bowling_team(teams: list[str], batting_team: Any,
                  context: str) -> str:
    if batting_team not in teams:
        raise CricsheetParseError(
            f"Batting team {batting_team!r} is not one of the match teams "
            f"{teams!r} ({context})."
        )
    return teams[1] if batting_team == teams[0] else teams[0]


def load_match(file_path: str | Path) -> dict:
    """Load and validate the top-level shape of one Cricsheet JSON file."""
    file_path = Path(file_path)
    try:
        with file_path.open("r", encoding="utf-8") as file:
            data = json.load(file)
    except FileNotFoundError as exc:
        raise CricsheetParseError(
            f"Cricsheet match file not found: {file_path}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise CricsheetParseError(
            f"Invalid JSON in {file_path} at line {exc.lineno}, "
            f"column {exc.colno}: {exc.msg}"
        ) from exc
    except OSError as exc:
        raise CricsheetParseError(
            f"Could not read Cricsheet file {file_path}: {exc}"
        ) from exc

    if not isinstance(data, dict):
        raise CricsheetParseError(
            f"Expected JSON root object in {file_path}."
        )
    if not isinstance(data.get("info"), dict):
        raise CricsheetParseError(
            f"Missing or invalid 'info' object in {file_path}."
        )
    if not isinstance(data.get("innings", []), list):
        raise CricsheetParseError(
            f"Expected 'innings' to be an array in {file_path}."
        )
    return data


def parse_match_metadata(data: dict, match_id: str) -> dict:
    """Extract match-level metadata without inventing missing source values."""
    context = _context(str(match_id))
    if not isinstance(data, dict):
        raise CricsheetParseError(f"Match data must be an object ({context}).")

    info = _require_mapping(data.get("info"), "info", context)
    teams = _get_teams(data, str(match_id))
    dates = info.get("dates") or []
    if not isinstance(dates, list):
        raise CricsheetParseError(
            f"Expected 'info.dates' to be an array ({context})."
        )

    event = info.get("event") or {}
    outcome = info.get("outcome") or {}
    toss = info.get("toss") or {}
    event = _require_mapping(event, "info.event", context)
    outcome = _require_mapping(outcome, "info.outcome", context)
    toss = _require_mapping(toss, "info.toss", context)
    by = _require_mapping(outcome.get("by") or {}, "info.outcome.by", context)

    if outcome.get("winner"):
        result_status = "won"
    else:
        result_status = outcome.get("result")

    return {
        "match_id": str(match_id),
        "date": dates[0] if dates else None,
        "competition": event.get("name"),
        "season": info.get("season"),
        "venue": info.get("venue"),
        "city": info.get("city"),
        "team_1": teams[0],
        "team_2": teams[1],
        "winner": outcome.get("winner"),
        "result_status": result_status,
        "result_method": outcome.get("method"),
        "winning_margin_runs": by.get("runs"),
        "winning_margin_wickets": by.get("wickets"),
        "toss_winner": toss.get("winner"),
        "toss_decision": toss.get("decision"),
        "match_type": info.get("match_type"),
        "gender": info.get("gender"),
    }


def _innings_list(data: dict, match_id: str) -> list:
    context = _context(str(match_id))
    if not isinstance(data, dict):
        raise CricsheetParseError(f"Match data must be an object ({context}).")
    innings = _require_list(data.get("innings", []), "innings", context)
    return innings


def _innings_end_reason(innings: dict) -> str | None:
    # Cricsheet JSON explicitly defines declared and forfeited.
    if innings.get("declared") is True:
        return "declared"
    if innings.get("forfeited") is True:
        return "forfeited"
    return None


def _classify_wicket(wicket: dict, context: str) -> bool | None:
    kind = wicket.get("kind")
    if not isinstance(kind, str) or not kind:
        LOGGER.warning("Wicket event has no valid dismissal kind (%s).", context)
        return None
    normalized = kind.strip().lower()

    if normalized in NON_DISMISSAL_KINDS:
        return False
    if normalized in DISMISSAL_KINDS:
        return True

    LOGGER.warning(
        "Unrecognised wicket kind %r; preserving event but not classifying "
        "it as a wicket lost (%s).",
        kind,
        context,
    )
    return None


def _parse_wicket_events(wickets: list, context: str) -> list[dict]:
    events = []
    for event_number, wicket in enumerate(wickets, start=1):
        event_context = f"{context}, wicket_event={event_number}"
        wicket = _require_mapping(wicket, "wickets[]", event_context)

        raw_fielders = wicket.get("fielders") or []
        raw_fielders = _require_list(
            raw_fielders, "wickets[].fielders", event_context
        )
        fielders = []
        for fielder in raw_fielders:
            if isinstance(fielder, dict):
                name = fielder.get("name")
                if name:
                    fielders.append(name)
            elif isinstance(fielder, str):
                fielders.append(fielder)
            else:
                LOGGER.warning(
                    "Unrecognised fielder representation %r (%s).",
                    fielder,
                    event_context,
                )

        kind = wicket.get("kind")
        events.append({
            "player_out": wicket.get("player_out"),
            "kind": kind,
            "fielders": fielders,
            "is_dismissal": _classify_wicket(wicket, event_context),
        })
    return events


def _iter_source_deliveries(innings: dict, context: str):
    overs = _require_list(innings.get("overs", []), "innings.overs", context)
    for over_position, over_data in enumerate(overs):
        over_context = f"{context}, over_position={over_position}"
        over_data = _require_mapping(over_data, "overs[]", over_context)
        over_number = over_data.get("over")
        if isinstance(over_number, bool) or not isinstance(over_number, int):
            raise CricsheetParseError(
                f"Over number must be an integer ({over_context}); "
                f"got {over_number!r}."
            )
        deliveries = _require_list(
            over_data.get("deliveries", []),
            "overs[].deliveries",
            over_context,
        )
        for ball_number, delivery in enumerate(deliveries, start=1):
            yield over_number, ball_number, delivery


def parse_innings(data: dict, match_id: str) -> list[dict]:
    """Extract innings totals and source-level innings metadata."""
    match_id = str(match_id)
    teams = _get_teams(data, match_id)
    records = []

    for innings_number, innings in enumerate(
        _innings_list(data, match_id), start=1
    ):
        context = _context(match_id, innings_number)
        innings = _require_mapping(innings, "innings[]", context)
        batting_team = innings.get("team")
        bowling_team = _bowling_team(teams, batting_team, context)

        target = _require_mapping(
            innings.get("target") or {}, "innings.target", context
        )
        target_runs = target.get("runs")
        if target_runs is not None:
            target_runs = _numeric(
                target_runs, "target.runs", context
            )
        target_overs = target.get("overs")
        if target_overs is not None:
            target_overs = _numeric(
                target_overs, "target.overs", context
            )

        total_runs = 0
        total_wicket_events = 0
        total_wickets = 0
        unknown_wicket_classifications = 0

        for over_number, ball_number, delivery in _iter_source_deliveries(
            innings, context
        ):
            delivery_context = _context(
                match_id, innings_number, over_number, ball_number
            )
            delivery = _require_mapping(
                delivery, "deliveries[]", delivery_context
            )
            runs = _require_mapping(
                delivery.get("runs"), "delivery.runs", delivery_context
            )
            total_runs += _numeric(
                runs.get("total"), "runs.total", delivery_context
            )

            wickets = _require_list(
                delivery.get("wickets", []),
                "delivery.wickets",
                delivery_context,
            )
            events = _parse_wicket_events(wickets, delivery_context)
            total_wicket_events += len(events)
            for event in events:
                if event["is_dismissal"] is True:
                    total_wickets += 1
                elif event["is_dismissal"] is None:
                    unknown_wicket_classifications += 1

        declared = innings.get("declared") is True
        forfeited = innings.get("forfeited") is True
        is_super_over = innings.get("super_over") is True
        penalty_runs = _require_mapping(
            innings.get("penalty_runs") or {},
            "innings.penalty_runs",
            context,
        )
        penalty_pre = penalty_runs.get("pre")
        penalty_post = penalty_runs.get("post")
        if penalty_pre is not None:
            penalty_pre = _numeric(
                penalty_pre, "innings.penalty_runs.pre", context
            )
        if penalty_post is not None:
            penalty_post = _numeric(
                penalty_post, "innings.penalty_runs.post", context
            )

        records.append({
            "match_id": match_id,
            "innings_number": innings_number,
            "batting_team": batting_team,
            "bowling_team": bowling_team,
            "target_runs": target_runs,
            "target_overs": target_overs,
            # Retain the complete source target object (including any
            # future source fields) as compact JSON text for CSV storage.
            "target_details": _json_text(target),
            "is_super_over": is_super_over,
            "is_declared": declared,
            "is_forfeited": forfeited,
            "innings_end_reason": _innings_end_reason(innings),
            "penalty_runs_pre": penalty_pre,
            "penalty_runs_post": penalty_post,
            # Delivery runs and innings-level penalty runs are kept
            # separately; total_runs includes both where present.
            "delivery_runs": total_runs,
            "total_runs": total_runs + (penalty_pre or 0) + (penalty_post or 0),
            # Count of classified dismissals, not raw wicket events.
            "total_wickets": total_wickets,
            "total_wicket_events": total_wicket_events,
            "unclassified_wicket_events": unknown_wicket_classifications,
        })

    return records


def parse_deliveries(data: dict, match_id: str) -> list[dict]:
    """Extract ordered delivery records, preserving all source extras/events."""
    match_id = str(match_id)
    teams = _get_teams(data, match_id)
    records = []
    seen_keys = set()
    previous_key_by_innings = {}

    for innings_number, innings in enumerate(
        _innings_list(data, match_id), start=1
    ):
        innings_context = _context(match_id, innings_number)
        innings = _require_mapping(innings, "innings[]", innings_context)
        batting_team = innings.get("team")
        bowling_team = _bowling_team(
            teams, batting_team, innings_context
        )
        is_super_over = innings.get("super_over") is True

        for over_number, ball_number, delivery in _iter_source_deliveries(
            innings, innings_context
        ):
            context = _context(
                match_id, innings_number, over_number, ball_number
            )
            delivery = _require_mapping(
                delivery, "deliveries[]", context
            )

            for required_field in (
                "actual_delivery", "batter", "bowler", "non_striker"
            ):
                if required_field not in delivery:
                    raise CricsheetParseError(
                        f"Missing required delivery field "
                        f"'{required_field}' ({context})."
                    )

            runs = _require_mapping(
                delivery.get("runs"), "delivery.runs", context
            )
            extras = _require_mapping(
                delivery.get("extras") or {}, "delivery.extras", context
            )
            wickets = _require_list(
                delivery.get("wickets", []),
                "delivery.wickets",
                context,
            )

            runs_batter = _numeric(
                runs.get("batter"), "runs.batter", context
            )
            runs_extras = _numeric(
                runs.get("extras"), "runs.extras", context
            )
            runs_total = _numeric(
                runs.get("total"), "runs.total", context
            )
            if runs_batter + runs_extras != runs_total:
                raise CricsheetParseError(
                    "Run reconciliation failed: "
                    f"{runs_batter} + {runs_extras} != {runs_total} "
                    f"({context})."
                )

            extra_values = {}
            for extra_name, extra_value in extras.items():
                if (
                    isinstance(extra_value, bool)
                    or not isinstance(extra_value, (int, float))
                ):
                    LOGGER.warning(
                        "Non-numeric extra %r=%r preserved in extras_details "
                        "but excluded from numeric extra totals (%s).",
                        extra_name,
                        extra_value,
                        context,
                    )
                    continue
                if extra_value < 0:
                    raise CricsheetParseError(
                        f"Negative extra value {extra_name}={extra_value} "
                        f"({context})."
                    )
                extra_values[extra_name] = extra_value

            wide_runs = extra_values.get("wides", 0)
            no_ball_runs = extra_values.get("noballs", 0)
            bye_runs = extra_values.get("byes", 0)
            legbye_runs = extra_values.get("legbyes", 0)
            penalty_runs = extra_values.get("penalty", 0)
            other_extra_runs = sum(
                value for key, value in extra_values.items()
                if key not in KNOWN_EXTRA_KEYS
            )

            unknown_extra_keys = sorted(
                key for key in extras if key not in KNOWN_EXTRA_KEYS
            )
            for key in unknown_extra_keys:
                LOGGER.warning(
                    "Unrecognised extras key %r preserved (%s).",
                    key,
                    context,
                )

            # Cricsheet's defined wides/no-balls keys indicate an illegal
            # delivery when their run value is positive.
            is_legal_delivery = (
                wide_runs == 0 and no_ball_runs == 0
            )

            wicket_events = _parse_wicket_events(wickets, context)
            fielders_involved = []
            for event in wicket_events:
                for fielder in event["fielders"]:
                    if fielder not in fielders_involved:
                        fielders_involved.append(fielder)

            canonical_key = (
                match_id, innings_number, over_number, ball_number
            )
            if canonical_key in seen_keys:
                raise CricsheetParseError(
                    f"Duplicate canonical delivery key {canonical_key!r}."
                )
            seen_keys.add(canonical_key)

            previous_key = previous_key_by_innings.get(innings_number)
            if previous_key is not None and (
                over_number, ball_number
            ) <= previous_key:
                raise CricsheetParseError(
                    "Source delivery order is not strictly increasing by "
                    f"(over_number, ball_number): previous={previous_key}, "
                    f"current={(over_number, ball_number)} ({context})."
                )
            previous_key_by_innings[innings_number] = (
                over_number, ball_number
            )

            actual_delivery = delivery.get("actual_delivery")
            if not isinstance(actual_delivery, str):
                # Cricsheet documents actual_delivery as a string. Preserve
                # the value's text form while warning about source deviation.
                LOGGER.warning(
                    "actual_delivery is not a string (%s); coercing to text.",
                    context,
                )
                actual_delivery = str(actual_delivery)

            record = {
                "match_id": match_id,
                "innings_number": innings_number,
                "over_number": over_number,
                # One-based source sequence within the over. This is not
                # the legal-ball number and remains unique after wides/no-balls.
                "ball_number": ball_number,
                # Source label, e.g. "0.1"; not a unique delivery key.
                "delivery_id": actual_delivery,
                "batting_team": batting_team,
                "bowling_team": bowling_team,
                "batter": delivery.get("batter"),
                "bowler": delivery.get("bowler"),
                "non_striker": delivery.get("non_striker"),
                "runs_batter": runs_batter,
                "runs_extras": runs_extras,
                "runs_total": runs_total,
                "runs_non_boundary": runs.get("non_boundary", False) is True,
                "is_legal_delivery": is_legal_delivery,
                "extra_wides": wide_runs,
                "extra_noballs": no_ball_runs,
                "extra_byes": bye_runs,
                "extra_legbyes": legbye_runs,
                "extra_penalty": penalty_runs,
                "extra_other": other_extra_runs,
                # All original extras, including unknown keys, retained.
                "extras_details": _json_text(extras),
                "unknown_extra_keys": _json_text(unknown_extra_keys),
                # True means at least one source wicket event occurred.
                # It does not mean that a wicket was necessarily lost.
                "is_wicket": bool(wicket_events),
                "wicket_event_count": len(wicket_events),
                "wickets_lost": sum(
                    event["is_dismissal"] is True
                    for event in wicket_events
                ),
                "unclassified_wicket_events": sum(
                    event["is_dismissal"] is None
                    for event in wicket_events
                ),
                "wicket_events": wicket_events,
                "fielders_involved": fielders_involved,
                "is_super_over": is_super_over,
            }
            records.append(record)

    return records


def validate_innings_totals(data: dict, deliveries: list[dict]) -> list[dict]:
    """Compare source delivery runs with parsed delivery runs per innings."""
    results = []
    match_id = "unknown"

    parsed_by_innings = {}
    for record in deliveries:
        innings_number = record["innings_number"]
        parsed_by_innings[innings_number] = (
            parsed_by_innings.get(innings_number, 0)
            + record["runs_total"]
        )

    for innings_number, innings in enumerate(
        _innings_list(data, match_id), start=1
    ):
        context = _context(match_id, innings_number)
        innings = _require_mapping(innings, "innings[]", context)
        expected_runs = 0

        for over_number, ball_number, delivery in _iter_source_deliveries(
            innings, context
        ):
            delivery_context = _context(
                match_id, innings_number, over_number, ball_number
            )
            delivery = _require_mapping(
                delivery, "deliveries[]", delivery_context
            )
            runs = _require_mapping(
                delivery.get("runs"), "delivery.runs", delivery_context
            )
            expected_runs += _numeric(
                runs.get("total"), "runs.total", delivery_context
            )

        parsed_runs = parsed_by_innings.get(innings_number, 0)
        results.append({
            "innings_number": innings_number,
            "expected_runs": expected_runs,
            "parsed_runs": parsed_runs,
            "runs_match": expected_runs == parsed_runs,
        })

    return results


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parents[2]
    match_file = (
        project_root / "data" / "raw" / "cricsheet" / "matches"
        / "1082591.json"
    )

    match_data = load_match(match_file)
    match_id = match_file.stem

    metadata = parse_match_metadata(match_data, match_id)
    innings_records = parse_innings(match_data, match_id)
    delivery_records = parse_deliveries(match_data, match_id)
    validation_results = validate_innings_totals(
        match_data, delivery_records
    )

    print("Match metadata:")
    print(metadata)
    print("\nInnings:")
    for record in innings_records:
        print(record)
    print(f"\nTotal deliveries: {len(delivery_records)}")
    print("\nFirst 5 deliveries:")
    for record in delivery_records[:5]:
        print(record)
    print("\nValidation:")
    for result in validation_results:
        print(result)