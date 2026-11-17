import unittest

import numpy as np
import pandas as pd

from research.natgas.cal.ema_walk import feature_table, quarter_models, select, window_fills


class CalendarEmaTest(unittest.TestCase):
    def test_half_hour_bar_is_stamped_when_closed_and_rewarms_after_roll(self):
        grid = pd.date_range("2026-01-01", periods=122, freq="30min", tz="UTC")
        prices = pd.DataFrame(index=grid)
        prices["close"] = 3 + np.arange(len(grid)) * 0.001
        prices["high"] = prices.close + 0.001
        prices["low"] = prices.close - 0.001
        prices["instrument_id"] = np.repeat([1, 2], [61, 61])
        features = feature_table(prices)
        self.assertEqual(features.ema_score.first_valid_index(), grid[60])
        self.assertTrue(features.loc[grid[62]:grid[120], "ema_score"].isna().all())
        self.assertEqual(features.loc[grid[121], "contract"], 2)
        self.assertGreater(features.loc[grid[121], "ema_score"], 0)
        prices.loc[grid[60]:, "close"] += 1
        changed = feature_table(prices)
        self.assertEqual(features.loc[grid[60], "ema_score"], changed.loc[grid[60], "ema_score"])

    def test_fills_do_not_cross_roll_and_missing_exit_is_visible(self):
        index = pd.DatetimeIndex([
            "2026-01-07 09:00", "2026-01-07 14:28", "2026-01-08 09:00",
        ], tz="America/New_York")
        prices = pd.DataFrame({"contract": ["A", "B", "B"], "open": [3.0, 2.99, 2.98]}, index=index)
        days = pd.date_range("2026-01-07", "2026-01-14")
        trace = window_fills(prices, days)
        self.assertEqual(list(trace.status), ["roll", "no_exit", "no_pair"])
        self.assertTrue(trace.gross_ticks.isna().all())

    def test_a_quarter_outcome_cannot_change_its_selections(self):
        days = pd.date_range("2010-01-01", "2014-12-31", freq="D")
        days = days[days.weekday.isin([2, 3])]
        scores = np.arange(len(days)) % 13 - 6
        history = pd.DataFrame({"ema_score": scores, "gross_ticks": scores + 4}, index=days)
        models = quarter_models(history)
        expected = select(history, models).loc["2014-03"]
        history.loc["2014-01":, "gross_ticks"] *= -1_000
        rerun = quarter_models(history)
        pd.testing.assert_series_equal(models.loc["2014Q1"], rerun.loc["2014Q1"])
        actual = select(history, rerun).loc["2014-03"]
        pd.testing.assert_series_equal(expected.adaptive, actual.adaptive)

    def test_no_training_history_skips_adaptive_and_keeps_base(self):
        history = pd.DataFrame(
            {"ema_score": [-1.0], "gross_ticks": [4.0]},
            index=pd.to_datetime(["2026-03-04"]),
        )
        selections = select(history, quarter_models(history))
        self.assertTrue(selections.base.iloc[0])
        self.assertTrue(selections.ema.iloc[0])
        self.assertFalse(selections.adaptive.iloc[0])
