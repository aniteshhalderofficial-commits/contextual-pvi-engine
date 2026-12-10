"""Data access layer for the Contextual PVI Engine.

Loads canonical Cricsheet datasets from data/processed.

Public functions:
    load_match_metadata()
    load_innings()
    load_deliveries()
    load_match()
"""

from pathlib import Path

import pandas as pd


# ---------------------------------------------------------
# Project paths
# ---------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]

PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

MATCH_METADATA_FILE = PROCESSED_DIR / "match_metadata.csv"
INNINGS_FILE = PROCESSED_DIR / "innings.csv"
DELIVERIES_FILE = PROCESSED_DIR / "deliveries.csv"


# ---------------------------------------------------------
# Required canonical columns
# ---------------------------------------------------------

METADATA_COLUMNS = {
    "match_id",
    "date",
    "competition",
    "team_1",
    "team_2",
    "gender",
    "match_type",
}

INNINGS_COLUMNS = {
    "match_id",
    "innings_number",
    "batting_team",
    "bowling_team",
    "total_runs",
    "total_wickets",
    "is_super_over",
}

DELIVERY_COLUMNS = {
    "match_id",
    "innings_number",
    "over_number",
    "ball_number",
    "delivery_id",
    "batter",
    "bowler",
    "runs_batter",
    "runs_extras",
    "runs_total",
    "is_legal_delivery",
    "is_wicket",
}


# ---------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------

def _validate_match_id(match_id):
    """Validate and normalize a Cricsheet match ID."""

    if match_id is None:
        raise ValueError("match_id cannot be None")

    match_id = str(match_id).strip()

    if not match_id:
        raise ValueError("match_id cannot be empty")

    return match_id


def _read_dataset(file_path, required_columns):
    """Read a canonical CSV and validate its required columns."""

    if not file_path.is_file():
        raise FileNotFoundError(
            f"Processed dataset not found: {file_path}"
        )

    df = pd.read_csv(
        file_path,
        dtype={"match_id": "string"},
        low_memory=False,
    )

    missing_columns = required_columns - set(df.columns)

    if missing_columns:
        raise ValueError(
            f"Dataset {file_path.name} is missing required columns: "
            + ", ".join(sorted(missing_columns))
        )

    return df


def _read_metadata():
    return _read_dataset(
        MATCH_METADATA_FILE,
        METADATA_COLUMNS,
    )


def _read_innings():
    return _read_dataset(
        INNINGS_FILE,
        INNINGS_COLUMNS,
    )


def _read_deliveries():
    return _read_dataset(
        DELIVERIES_FILE,
        DELIVERY_COLUMNS,
    )


def _filter_match(df, match_id):
    """Filter a dataset by match ID and return an independent DataFrame."""

    return (
        df.loc[df["match_id"] == match_id]
        .reset_index(drop=True)
        .copy()
    )


def _sort_innings(df):
    """Return innings in ascending innings-number order."""

    return (
        df.sort_values(
            by=["innings_number"],
            kind="stable",
        )
        .reset_index(drop=True)
    )


def _sort_deliveries(df):
    """Return deliveries in canonical chronological order."""

    return (
        df.sort_values(
            by=[
                "innings_number",
                "over_number",
                "ball_number",
            ],
            kind="stable",
        )
        .reset_index(drop=True)
    )


# ---------------------------------------------------------
# Public data access functions
# ---------------------------------------------------------

def load_match_metadata(match_id=None):
    """Load match metadata.

    Parameters
    ----------
    match_id : str or int, optional
        If provided, return metadata for only this match.
        If omitted, return metadata for all matches.

    Returns
    -------
    pandas.DataFrame
        Match metadata records.
    """

    df = _read_metadata()

    if match_id is not None:
        match_id = _validate_match_id(match_id)
        df = _filter_match(df, match_id)

    return df.reset_index(drop=True)


def load_innings(match_id):
    """Load innings data for a specific match.

    Parameters
    ----------
    match_id : str or int
        Cricsheet match ID.

    Returns
    -------
    pandas.DataFrame
        Innings records sorted by innings number.

        Returns an empty DataFrame if the match is not found.
    """

    match_id = _validate_match_id(match_id)

    df = _read_innings()
    df = _filter_match(df, match_id)

    return _sort_innings(df)


def load_deliveries(match_id, innings_number=None):
    """Load deliveries for a specific match.

    Parameters
    ----------
    match_id : str or int
        Cricsheet match ID.

    innings_number : int, optional
        If provided, return deliveries for only this innings.

    Returns
    -------
    pandas.DataFrame
        Deliveries sorted by innings, over and ball number.

        Returns an empty DataFrame if the match or innings
        is not found.
    """

    match_id = _validate_match_id(match_id)

    if innings_number is not None:
        if isinstance(innings_number, bool) or not isinstance(
            innings_number, int
        ):
            raise TypeError("innings_number must be an integer")

        if innings_number < 1:
            raise ValueError("innings_number must be positive")

    df = _read_deliveries()
    df = _filter_match(df, match_id)

    if innings_number is not None:
        df = df.loc[
            df["innings_number"] == innings_number
        ].reset_index(drop=True)

    return _sort_deliveries(df)


def load_match(match_id):
    """Load all canonical data for a specific match.

    Parameters
    ----------
    match_id : str or int
        Cricsheet match ID.

    Returns
    -------
    dict
        {
            "match_metadata": pandas.DataFrame,
            "innings": pandas.DataFrame,
            "deliveries": pandas.DataFrame,
        }

        Each DataFrame is independently loaded and filtered.
        Empty DataFrames are returned if the match is not found.
    """

    match_id = _validate_match_id(match_id)

    # Read each canonical dataset exactly once.
    metadata_df = _read_metadata()
    innings_df = _read_innings()
    deliveries_df = _read_deliveries()

    # Filter each dataset.
    metadata = _filter_match(metadata_df, match_id)
    innings = _filter_match(innings_df, match_id)
    deliveries = _filter_match(deliveries_df, match_id)

    # Apply deterministic ordering.
    innings = _sort_innings(innings)
    deliveries = _sort_deliveries(deliveries)

    return {
        "match_metadata": metadata,
        "innings": innings,
        "deliveries": deliveries,
    }