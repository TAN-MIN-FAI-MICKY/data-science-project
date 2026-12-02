"""Data preparation and summaries for the bike-sharing analysis."""

import pandas as pd


SEASON_LABELS = {1: "Spring", 2: "Summer", 3: "Fall", 4: "Winter"}
WEATHER_LABELS = {
    1: "Clear / partly cloudy",
    2: "Mist / cloudy",
    3: "Light rain / snow",
    4: "Heavy rain / snow",
}
REQUIRED_COLUMNS = {"dteday", "season", "weathersit", "temp", "atemp", "cnt"}


def prepare_daily_data(source: pd.DataFrame) -> pd.DataFrame:
    """Validate source columns and add analysis-friendly dates, labels, and values."""
    missing_columns = REQUIRED_COLUMNS - set(source.columns)
    if missing_columns:
        missing = ", ".join(sorted(missing_columns))
        raise ValueError(f"Missing required columns: {missing}")

    data = source.copy()
    data["date"] = pd.to_datetime(
        data["dteday"], format="%Y-%m-%d", errors="coerce"
    )
    if data["date"].isna().any():
        raise ValueError("Column 'dteday' contains missing or invalid dates.")

    for column in ("atemp", "cnt", "season", "weathersit"):
        data[column] = pd.to_numeric(data[column], errors="coerce")
        if data[column].isna().any():
            raise ValueError(f"Column '{column}' contains missing or invalid values.")

    if data["cnt"].lt(0).any():
        raise ValueError("Column 'cnt' cannot contain negative rental counts.")

    data["season_name"] = data["season"].map(SEASON_LABELS)
    if data["season_name"].isna().any():
        raise ValueError("Column 'season' contains an unsupported category.")

    data["weather_name"] = data["weathersit"].map(WEATHER_LABELS)
    if data["weather_name"].isna().any():
        raise ValueError("Column 'weathersit' contains an unsupported category.")

    data = data.rename(columns={"cnt": "total_rentals"})
    return data.sort_values("date").reset_index(drop=True)


def summarize_monthly_rentals(data: pd.DataFrame) -> pd.DataFrame:
    """Return the mean daily rentals for each calendar month represented."""
    if data.empty:
        raise ValueError("Cannot summarize an empty daily dataset.")

    return (
        data.set_index("date")["total_rentals"]
        .resample("MS")
        .mean()
        .dropna()
        .reset_index(name="mean_daily_rentals")
    )


def summarize_weather_rentals(data: pd.DataFrame) -> pd.DataFrame:
    """Return mean daily rentals for each weather category."""
    if data.empty:
        raise ValueError("Cannot summarize an empty daily dataset.")

    return (
        data.groupby("weather_name", as_index=False)["total_rentals"]
        .mean()
        .rename(columns={"total_rentals": "mean_daily_rentals"})
        .sort_values("mean_daily_rentals", ascending=False)
        .reset_index(drop=True)
    )


def calculate_atemp_correlation(data: pd.DataFrame) -> float:
    """Return the Pearson correlation between normalized atemp and daily rentals."""
    if data.empty:
        raise ValueError("Cannot calculate correlation for an empty daily dataset.")

    correlation = data["atemp"].corr(data["total_rentals"])
    if pd.isna(correlation):
        raise ValueError("Cannot calculate correlation from constant or invalid values.")
    return float(correlation)
