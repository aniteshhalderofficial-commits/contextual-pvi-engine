"""Automated edge-case tests for the Cricsheet data parser.

Run from the project root:
    python -m pytest src/data_pipeline/test_edge_cases.py -v

Historical integration tests use selected Cricsheet matches.
Synthetic unit tests verify parser behaviour using controlled input.
"""

from pathlib import Path

import pytest

from .parser import (
    load_match,
    parse_match_metadata,
    parse_innings,
    parse_deliveries,
    validate_innings_totals,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]

MATCHES_DIR = (
    PROJECT_ROOT
    / "data"
    / "raw"
    / "cricsheet"
    / "matches"
)


# ---------------------------------------------------------
# Historical integration test matches
# ---------------------------------------------------------

EDGE_CASES = [
    ("super_over", "1023647"),
    ("dls", "1003861"),
    ("penalty", "1068309"),
    ("non_boundary", "1023631"),
    ("multi_wicket", "1130684"),
    ("no_ball", "1001349"),
    ("wide", "1001349"),
]


def load_historical_match(match_id):
    """Load one selected historical match through the real parser."""

    match_file = MATCHES_DIR / f"{match_id}.json"

    if not match_file.is_file():
        pytest.skip(f"Raw Cricsheet file unavailable: {match_file}")

    data = load_match(match_file)

    metadata = parse_match_metadata(data, match_id)
    innings = parse_innings(data, match_id)
    deliveries = parse_deliveries(data, match_id)
    validation = validate_innings_totals(data, deliveries)

    return metadata, innings, deliveries, validation


@pytest.mark.parametrize(
    "case_name,match_id",
    EDGE_CASES,
    ids=[case[0] for case in EDGE_CASES],
)
def test_historical_match_contains_expected_edge_case(
    case_name,
    match_id,
):
    """Verify that each selected match contains its expected scenario."""

    metadata, innings, deliveries, validation = load_historical_match(
        match_id
    )

    # Every selected match must pass innings delivery-run reconciliation.
    assert validation, "No innings validation results were returned"
    assert all(
        result["runs_match"] for result in validation
    ), f"Innings run reconciliation failed for {match_id}"

    if case_name == "super_over":
        assert any(
            record["is_super_over"] for record in innings
        ), "Expected at least one Super Over innings"

        assert any(
            record["is_super_over"] for record in deliveries
        ), "Expected Super Over deliveries to be marked"

    elif case_name == "dls":
        assert metadata["result_method"] == "D/L"

        target_innings = [
            record for record in innings
            if record["target_runs"] is not None
        ]

        assert target_innings, "Expected an innings target in D/L match"

        assert any(
            record["target_runs"] > 0
            and record["target_overs"] is not None
            and record["target_overs"] > 0
            for record in target_innings
        ), "Expected positive revised target runs and overs"

    elif case_name == "penalty":
        assert any(
            record["extra_penalty"] > 0
            for record in deliveries
        ), "Expected positive penalty extras"

    elif case_name == "non_boundary":
        assert any(
            record["runs_non_boundary"]
            for record in deliveries
        ), "Expected a non-boundary delivery"

    elif case_name == "multi_wicket":
        multi_wicket_deliveries = [
            record for record in deliveries
            if record["wicket_event_count"] > 1
        ]

        assert multi_wicket_deliveries, (
            "Expected at least one delivery with multiple wicket events"
        )

        for record in multi_wicket_deliveries:
            assert record["wicket_event_count"] == len(
                record["wicket_events"]
            )
            assert record["wickets_lost"] == sum(
                event["is_dismissal"] is True
                for event in record["wicket_events"]
            )

    elif case_name == "no_ball":
        no_ball_deliveries = [
            record for record in deliveries
            if record["extra_noballs"] > 0
        ]

        assert no_ball_deliveries, "Expected positive no-ball extras"

        assert all(
            not record["is_legal_delivery"]
            for record in no_ball_deliveries
        ), "No-ball deliveries must be illegal"

    elif case_name == "wide":
        wide_deliveries = [
            record for record in deliveries
            if record["extra_wides"] > 0
        ]

        assert wide_deliveries, "Expected positive wide extras"

        assert all(
            not record["is_legal_delivery"]
            for record in wide_deliveries
        ), "Wide deliveries must be illegal"


# ---------------------------------------------------------
# Synthetic test-data helpers
# ---------------------------------------------------------

def make_delivery(
    ball_number,
    batter_runs=0,
    extras=None,
    wickets=None,
    non_boundary=False,
):
    """Create a minimal valid Cricsheet delivery object."""

    extras = extras or {}
    wickets = wickets or []

    runs_extras = sum(extras.values())
    runs_total = batter_runs + runs_extras

    runs = {
        "batter": batter_runs,
        "extras": runs_extras,
        "total": runs_total,
    }

    if non_boundary:
        runs["non_boundary"] = True

    delivery = {
        "actual_delivery": f"0.{ball_number}",
        "batter": "Batter A",
        "bowler": "Bowler A",
        "non_striker": "Batter B",
        "runs": runs,
        "wickets": wickets,
    }

    if extras:
        delivery["extras"] = extras

    return delivery


def make_match(
    deliveries,
    *,
    super_over=False,
    target=None,
    result_method=None,
):
    """Create a minimal valid two-team Cricsheet match."""

    info = {
        "teams": ["Team A", "Team B"],
        "dates": ["2025-01-01"],
        "gender": "male",
        "match_type": "T20",
        "outcome": {},
    }

    if result_method is not None:
        info["outcome"]["method"] = result_method

    innings = {
        "team": "Team A",
        "overs": [
            {
                "over": 0,
                "deliveries": deliveries,
            }
        ],
    }

    if super_over:
        innings["super_over"] = True

    if target is not None:
        innings["target"] = target

    return {
        "info": info,
        "innings": [innings],
    }


# ---------------------------------------------------------
# Synthetic parser unit tests
# ---------------------------------------------------------

def test_retired_hurt_is_preserved_but_not_counted_as_wicket():
    """Retired hurt is an event, not a dismissal."""

    deliveries_source = [
        make_delivery(
            1,
            wickets=[
                {
                    "player_out": "Batter A",
                    "kind": "retired hurt",
                }
            ],
        ),
        make_delivery(
            2,
            wickets=[
                {
                    "player_out": "Batter B",
                    "kind": "retired not out",
                }
            ],
        ),
        make_delivery(
            3,
            wickets=[
                {
                    "player_out": "Batter C",
                    "kind": "retired out",
                }
            ],
        ),
    ]

    data = make_match(deliveries_source)
    deliveries = parse_deliveries(data, "synthetic_retirement")
    innings = parse_innings(data, "synthetic_retirement")

    assert len(deliveries) == 3

    assert deliveries[0]["wicket_event_count"] == 1
    assert deliveries[0]["wickets_lost"] == 0
    assert deliveries[0]["wicket_events"][0]["kind"] == "retired hurt"
    assert deliveries[0]["wicket_events"][0]["is_dismissal"] is False

    assert deliveries[1]["wickets_lost"] == 0
    assert deliveries[1]["wicket_events"][0]["kind"] == "retired not out"
    assert deliveries[1]["wicket_events"][0]["is_dismissal"] is False

    assert deliveries[2]["wickets_lost"] == 1
    assert deliveries[2]["wicket_events"][0]["kind"] == "retired out"
    assert deliveries[2]["wicket_events"][0]["is_dismissal"] is True

    assert innings[0]["total_wicket_events"] == 3
    assert innings[0]["total_wickets"] == 1


def test_multiple_wicket_events_count_actual_dismissals():
    """Multiple wicket events are preserved and classified individually."""

    wickets = [
        {
            "player_out": "Batter A",
            "kind": "caught",
            "fielders": [{"name": "Fielder A"}],
        },
        {
            "player_out": "Batter B",
            "kind": "run out",
            "fielders": [{"name": "Fielder B"}],
        },
    ]

    data = make_match([
        make_delivery(1, wickets=wickets)
    ])

    deliveries = parse_deliveries(data, "synthetic_multi_wicket")
    innings = parse_innings(data, "synthetic_multi_wicket")

    record = deliveries[0]

    assert record["wicket_event_count"] == 2
    assert record["wickets_lost"] == 2
    assert record["is_wicket"] is True
    assert record["unclassified_wicket_events"] == 0

    assert innings[0]["total_wicket_events"] == 2
    assert innings[0]["total_wickets"] == 2


def test_run_out_preserves_dismissal_kind_and_player():
    """Run-out events retain the dismissed batter and dismissal kind."""

    wicket = {
        "player_out": "Batter A",
        "kind": "run out",
        "fielders": [{"name": "Fielder A"}],
    }

    data = make_match([
        make_delivery(1, wickets=[wicket])
    ])

    deliveries = parse_deliveries(data, "synthetic_run_out")
    record = deliveries[0]

    assert record["wicket_event_count"] == 1
    assert record["wickets_lost"] == 1
    assert record["wicket_events"][0]["kind"] == "run out"
    assert record["wicket_events"][0]["player_out"] == "Batter A"
    assert "Fielder A" in record["fielders_involved"]


def test_wides_and_no_balls_are_illegal_deliveries():
    """Positive wides/no-balls are illegal; ordinary balls are legal."""

    data = make_match([
        make_delivery(1, extras={"wides": 1}),
        make_delivery(2, extras={"noballs": 1}),
        make_delivery(3, batter_runs=1),
    ])

    deliveries = parse_deliveries(data, "synthetic_extras")

    assert deliveries[0]["extra_wides"] == 1
    assert deliveries[0]["is_legal_delivery"] is False

    assert deliveries[1]["extra_noballs"] == 1
    assert deliveries[1]["is_legal_delivery"] is False

    assert deliveries[2]["is_legal_delivery"] is True


def test_super_over_flag_is_preserved_on_innings_and_deliveries():
    """Super Over status is propagated to all deliveries in that innings."""

    data = make_match(
        [make_delivery(1, batter_runs=2)],
        super_over=True,
    )

    innings = parse_innings(data, "synthetic_super_over")
    deliveries = parse_deliveries(data, "synthetic_super_over")

    assert innings[0]["is_super_over"] is True
    assert deliveries
    assert all(
        record["is_super_over"] is True
        for record in deliveries
    )


def test_dls_method_and_target_values_are_preserved():
    """D/L result method and innings target values remain available."""

    data = make_match(
        [make_delivery(1, batter_runs=1)],
        target={"runs": 75, "overs": 8},
        result_method="D/L",
    )

    metadata = parse_match_metadata(data, "synthetic_dls")
    innings = parse_innings(data, "synthetic_dls")

    assert metadata["result_method"] == "D/L"
    assert innings[0]["target_runs"] == 75
    assert innings[0]["target_overs"] == 8


def test_non_boundary_flag_is_preserved():
    """The source non-boundary indicator is retained."""

    data = make_match([
        make_delivery(
            1,
            batter_runs=4,
            non_boundary=True,
        )
    ])

    deliveries = parse_deliveries(data, "synthetic_non_boundary")

    assert deliveries[0]["runs_batter"] == 4
    assert deliveries[0]["runs_non_boundary"] is True


def test_innings_run_reconciliation_passes():
    """Parsed delivery runs reconcile with source innings delivery runs."""

    data = make_match([
        make_delivery(1, batter_runs=2),
        make_delivery(2, extras={"wides": 1}),
        make_delivery(3, batter_runs=4),
    ])

    deliveries = parse_deliveries(data, "synthetic_run_reconciliation")
    validation = validate_innings_totals(data, deliveries)

    assert len(validation) == 1
    assert validation[0]["expected_runs"] == 7
    assert validation[0]["parsed_runs"] == 7
    assert validation[0]["runs_match"] is True


def test_load_match_rejects_malformed_json(tmp_path):
    """Malformed JSON should produce the parser's documented exception."""

    from .parser import CricsheetParseError

    malformed_file = tmp_path / "malformed.json"
    malformed_file.write_text(
        '{"info": ',
        encoding="utf-8",
    )

    with pytest.raises(CricsheetParseError):
        load_match(malformed_file)