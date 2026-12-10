"""Unit tests for precipitation and temperature event detection."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from storyline.events import (  # noqa: E402
    PrecipitationThresholds,
    TemperatureThresholds,
    analyze_precipitation,
    analyze_temperature,
    detect_excessive_7day_rainfall,
    detect_heavy_rainfall,
    detect_low_14day_rainfall,
    detect_low_rainfall,
    detect_significant_rainfall,
)
from storyline.weather import SeasonalWeather  # noqa: E402


def _season(
    dates,
    *,
    precip_in=0.0,
    temp_max_f=80.0,
    temp_min_f=60.0,
) -> SeasonalWeather:
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(list(dates)),
            "precip_in": np.full(len(dates), precip_in, dtype="float64"),
            "temp_max_f": np.full(len(dates), temp_max_f, dtype="float64"),
            "temp_min_f": np.full(len(dates), temp_min_f, dtype="float64"),
            "temp_mean_f": np.full(len(dates), (temp_max_f + temp_min_f) / 2, dtype="float64"),
        }
    )
    frame["gdu_f"] = 0.0
    frame["gdu_f_cumulative"] = 0.0
    return SeasonalWeather(year=int(frame["date"].dt.year.iloc[0]), frame=frame)


class RainfallIntensityTests(unittest.TestCase):
    def _mixed_season(self) -> SeasonalWeather:
        dates = pd.date_range("2022-05-01", "2022-05-20")
        season = _season(dates)
        season.frame.loc[1, "precip_in"] = 1.2  # May 2
        season.frame.loc[2, "precip_in"] = 1.5  # May 3, same cluster
        season.frame.loc[10, "precip_in"] = 2.0  # May 11, separate
        return season

    def test_significant_events_consolidated_at_one_inch(self) -> None:
        events = detect_significant_rainfall(
            self._mixed_season(), PrecipitationThresholds(merge_gap_days=2)
        )
        self.assertEqual(len(events), 2)
        self.assertTrue(all(e.event_type == "significant_rainfall" for e in events))
        self.assertEqual(events[0].start_date, "2022-05-02")
        self.assertEqual(events[0].end_date, "2022-05-03")
        self.assertEqual(events[0].days, 2)
        self.assertAlmostEqual(events[0].measured_value, 1.5)
        self.assertAlmostEqual(events[1].measured_value, 2.0)

    def test_heavy_events_require_two_inches(self) -> None:
        events = detect_heavy_rainfall(
            self._mixed_season(), PrecipitationThresholds(merge_gap_days=2)
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, "heavy_rainfall")
        self.assertEqual(events[0].start_date, "2022-05-11")
        self.assertAlmostEqual(events[0].measured_value, 2.0)

    def test_reporting_rounding_can_make_two_inches_heavy(self) -> None:
        dates = pd.date_range("2022-05-01", "2022-05-05")
        season = _season(dates)
        season.frame.loc[2, "precip_in"] = 1.9965  # displays as 2.00 in
        events = detect_heavy_rainfall(season, PrecipitationThresholds())
        self.assertEqual(len(events), 1)
        self.assertAlmostEqual(events[0].measured_value, 1.9965)

    def test_significant_and_heavy_are_distinct_event_types(self) -> None:
        season = self._mixed_season()
        significant = detect_significant_rainfall(season, PrecipitationThresholds())
        heavy = detect_heavy_rainfall(season, PrecipitationThresholds())
        self.assertTrue(
            all(e.event_type == "significant_rainfall" for e in significant)
        )
        self.assertTrue(all(e.event_type == "heavy_rainfall" for e in heavy))


class ExcessiveSevenDayTests(unittest.TestCase):
    def test_rolling_seven_day_total_triggers(self) -> None:
        dates = pd.date_range("2022-05-01", "2022-05-12")
        season = _season(dates)
        season.frame.loc[0:6, "precip_in"] = 0.5  # 3.5 in over 7 days
        events = detect_excessive_7day_rainfall(
            season, PrecipitationThresholds(excessive_7day_in=3.0)
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].start_date, "2022-05-01")
        self.assertEqual(events[0].end_date, "2022-05-08")
        self.assertAlmostEqual(events[0].measured_value, 3.5)

    def test_below_threshold_is_not_reported(self) -> None:
        dates = pd.date_range("2022-05-01", "2022-05-12")
        season = _season(dates)
        season.frame.loc[0:6, "precip_in"] = 0.25  # 1.75 in over 7 days
        events = detect_excessive_7day_rainfall(
            season, PrecipitationThresholds(excessive_7day_in=3.0)
        )
        self.assertEqual(events, [])


class LowRainfallTests(unittest.TestCase):
    def test_runs_shorter_than_minimum_are_ignored(self) -> None:
        dates = pd.date_range("2022-05-01", "2022-06-09")
        season = _season(dates)
        season.frame.loc[10, "precip_in"] = 1.0  # one wet day breaks the run
        events = detect_low_rainfall(
            season,
            PrecipitationThresholds(low_rain_day_in=0.10, min_low_rain_days=14),
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].start_date, "2022-05-12")
        self.assertEqual(events[0].end_date, "2022-06-09")
        self.assertEqual(events[0].days, 29)

    def test_longest_low_rain_period(self) -> None:
        dates = pd.date_range("2022-05-01", "2022-06-30")
        season = _season(dates)
        season.frame.loc[5, "precip_in"] = 0.5
        precipitation = analyze_precipitation(season)
        self.assertGreaterEqual(precipitation.longest_low_rain_days, 14)


class Low14DayRainfallTests(unittest.TestCase):
    def test_dry_14_day_window_is_flagged(self) -> None:
        dates = pd.date_range("2022-05-01", "2022-05-30")
        season = _season(dates)  # no rain
        events = detect_low_14day_rainfall(season, PrecipitationThresholds())
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, "low_14day_rainfall")
        self.assertEqual(events[0].start_date, "2022-05-01")
        self.assertEqual(events[0].end_date, "2022-05-30")
        self.assertEqual(events[0].unit, "in/14d")
        self.assertAlmostEqual(events[0].measured_value, 0.0)
        self.assertAlmostEqual(events[0].threshold, 0.25)

    def test_window_at_or_above_quarter_inch_is_not_flagged(self) -> None:
        dates = pd.date_range("2022-05-01", "2022-05-14")
        season = _season(dates)
        season.frame.loc[0, "precip_in"] = 0.30
        events = detect_low_14day_rainfall(season, PrecipitationThresholds())
        self.assertEqual(events, [])

    def test_low_rain_metrics_are_not_a_drought_claim(self) -> None:
        dates = pd.date_range("2022-05-01", "2022-05-30")
        payload = analyze_precipitation(_season(dates)).to_dict()
        self.assertIn("not a drought classification", payload["rainfall_note"])
        labels = " ".join(event["label"] for event in payload["events"]).lower()
        self.assertNotIn("drought", labels)


class TemperatureEventTests(unittest.TestCase):
    def _july_to_october(self) -> SeasonalWeather:
        dates = pd.date_range("2022-07-01", "2022-10-31")
        season = _season(dates)
        season.frame.loc[0:4, "temp_max_f"] = 92.0  # Jul 1-5
        season.frame.loc[6:8, "temp_max_f"] = 96.0  # Jul 7-9
        season.frame.loc[season.frame["date"] == "2022-10-10", "temp_min_f"] = 31.0
        season.frame.loc[season.frame["date"] == "2022-10-20", "temp_min_f"] = 27.0
        return season

    def test_heat_day_counts_and_waves(self) -> None:
        analysis = analyze_temperature(
            self._july_to_october(), TemperatureThresholds(heat_wave_min_days=3)
        )
        self.assertEqual(analysis.days_ge_90f, 8)
        self.assertEqual(analysis.days_ge_95f, 3)
        self.assertEqual(len(analysis.heat_waves), 2)
        self.assertEqual(analysis.heat_waves[0].days, 5)

    def test_first_fall_frost_and_freeze(self) -> None:
        analysis = analyze_temperature(self._july_to_october())
        self.assertIsNotNone(analysis.first_fall_frost)
        self.assertIsNotNone(analysis.first_fall_freeze)
        self.assertEqual(analysis.first_fall_frost.start_date, "2022-10-10")
        self.assertEqual(analysis.first_fall_freeze.start_date, "2022-10-20")
        self.assertIn("2022-10-10", analysis.frost_day_dates)
        self.assertIn("2022-10-20", analysis.freeze_day_dates)

    def test_event_serialization_contains_measured_values(self) -> None:
        analysis = analyze_temperature(self._july_to_october())
        payload = analysis.events[0].to_dict()
        self.assertIn("event_type", payload)
        self.assertIn("start_date", payload)
        self.assertIn("measured_value", payload)
        self.assertIn("threshold", payload)


if __name__ == "__main__":
    unittest.main()
