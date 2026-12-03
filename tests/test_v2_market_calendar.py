from __future__ import annotations
import unittest, tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from v2.market_calendar import session_state, load_holidays

IST=ZoneInfo("Asia/Kolkata")

class MarketCalendarTests(unittest.TestCase):
    def test_before_open_waits(self):
        state,_=session_state(datetime(2026,12,3,9,0,tzinfo=IST),{})
        self.assertEqual(state,"WAIT")
    def test_regular_single_stock_derivatives_session_open(self):
        state,_=session_state(datetime(2026,12,3,15,44,tzinfo=IST),{})
        self.assertEqual(state,"OPEN")
    def test_session_closes_at_1545(self):
        state,_=session_state(datetime(2026,12,3,15,45,tzinfo=IST),{})
        self.assertEqual(state,"CLOSED")
    def test_weekend_closed(self):
        state,_=session_state(datetime(2026,12,5,11,0,tzinfo=IST),{})
        self.assertEqual(state,"CLOSED")
    def test_exchange_holiday_closed(self):
        state,reason=session_state(datetime(2026,12,25,11,0,tzinfo=IST),{"2026-12-25":"Christmas"})
        self.assertEqual(state,"CLOSED"); self.assertEqual(reason,"Christmas")
    def test_unknown_calendar_year_fails_closed(self):
        state,reason=session_state(datetime(2027,1,4,10,0,tzinfo=IST),{"2026-12-25":"Christmas"})
        self.assertEqual(state,"CLOSED")
        self.assertIn("No NSE holiday calendar loaded",reason)

    def test_missing_holiday_calendar_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(FileNotFoundError):
                load_holidays(Path(folder) / "missing.csv")

    def test_2026_holidays_match_official_list_not_local_jan15_closure(self):
        from pathlib import Path
        path=Path(__file__).resolve().parents[1]/"config"/"nse_holidays_2026.csv"
        holidays=load_holidays(path)
        self.assertNotIn("2026-01-15",holidays)
        self.assertIn("2026-12-25",holidays)

    def test_csv_holiday_loader(self):
        from pathlib import Path
        path=Path(__file__).resolve().parents[1]/"config"/"nse_holidays_2026.csv"
        self.assertIn("2026-12-25",load_holidays(path))

if __name__=="__main__": unittest.main(verbosity=2)
