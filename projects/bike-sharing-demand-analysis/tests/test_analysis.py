from pathlib import Path

import pandas as pd
import pytest

from analysis import (
    calculate_atemp_correlation,
    prepare_daily_data,
    summarize_monthly_rentals,
    summarize_weather_rentals,
)


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_day.csv"


@pytest.fixture
def daily_data():
    return prepare_daily_data(pd.read_csv(FIXTURE_PATH))


def test_prepare_daily_data_creates_date_and_readable_categories(daily_data):
    assert pd.api.types.is_datetime64_any_dtype(daily_data["date"])
    assert daily_data["total_rentals"].tolist() == [30, 50, 70, 90]
    assert daily_data["season_name"].tolist() == [
        "Winter",
        "Winter",
        "Spring",
        "Spring",
    ]
    assert daily_data["weather_name"].tolist() == [
        "Clear / partly cloudy",
        "Light rain / snow",
        "Mist / cloudy",
        "Clear / partly cloudy",
    ]


def test_prepare_daily_data_uses_uci_season_codes():
    source = pd.read_csv(FIXTURE_PATH).assign(season=[1, 2, 3, 4])

    assert prepare_daily_data(source)["season_name"].tolist() == [
        "Winter",
        "Spring",
        "Summer",
        "Fall",
    ]


def test_prepare_daily_data_rejects_missing_required_column():
    source = pd.read_csv(FIXTURE_PATH).drop(columns="cnt")

    with pytest.raises(ValueError, match="cnt"):
        prepare_daily_data(source)

    source = pd.read_csv(FIXTURE_PATH).drop(columns="temp")

    with pytest.raises(ValueError, match="temp"):
        prepare_daily_data(source)


def test_prepare_daily_data_rejects_invalid_dates_and_negative_rentals():
    source = pd.read_csv(FIXTURE_PATH)
    source.loc[0, "dteday"] = "not-a-date"

    with pytest.raises(ValueError, match="dteday"):
        prepare_daily_data(source)

    source = pd.read_csv(FIXTURE_PATH)
    source.loc[0, "cnt"] = -1

    with pytest.raises(ValueError, match="cnt"):
        prepare_daily_data(source)


def test_summarize_monthly_rentals_returns_monthly_means(daily_data):
    result = summarize_monthly_rentals(daily_data)

    assert result["date"].dt.strftime("%Y-%m").tolist() == [
        "2011-01",
        "2011-02",
    ]
    assert result["mean_daily_rentals"].tolist() == [40.0, 80.0]


def test_summarize_weather_rentals_returns_group_means(daily_data):
    result = summarize_weather_rentals(daily_data).set_index("weather_name")

    assert result.loc["Clear / partly cloudy", "mean_daily_rentals"] == 60.0
    assert result.loc["Mist / cloudy", "mean_daily_rentals"] == 70.0
    assert result.loc["Light rain / snow", "mean_daily_rentals"] == 50.0


def test_calculate_atemp_correlation_uses_atemp_and_rentals(daily_data):
    result = calculate_atemp_correlation(daily_data)
    expected = daily_data["atemp"].corr(daily_data["total_rentals"])

    assert result == pytest.approx(expected)


def test_summaries_reject_empty_data():
    empty = pd.DataFrame(
        columns=["date", "atemp", "total_rentals", "weather_name"]
    )

    with pytest.raises(ValueError):
        summarize_monthly_rentals(empty)

    with pytest.raises(ValueError):
        summarize_weather_rentals(empty)

    with pytest.raises(ValueError):
        calculate_atemp_correlation(empty)
