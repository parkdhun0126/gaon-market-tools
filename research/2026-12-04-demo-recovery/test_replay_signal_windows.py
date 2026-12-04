"""Public synthetic example. Run this file directly with Python 3.10+."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from replay_signal_windows import summarize


class SignalReplayTest(unittest.TestCase):
    def test_retry_missing_minute_and_signal_minute_exclusion(self):
        with TemporaryDirectory() as tmp:
            day = Path(tmp) / "2000-01-03"
            diagnostics = day / "DIAGNOSTICS"
            capture = day / "BACKTEST" / "WS_OBSERVED" / "example"
            diagnostics.mkdir(parents=True)
            capture.mkdir(parents=True)
            events = []
            for stage in ("FIRST_BUY_SIGNAL", "ORDER_AUTHORITY_PRECHECK_BLOCKED",
                          "ORDER_AUTHORITY_PRECHECK_BLOCKED", "ENTRY_INTENT_CANCELLED"):
                payload = dict(stage=stage, symbol="000000", signal_opportunity_id="example",
                               blockers=["ORDER_RECOVERY_PENDING"], reason="ORDER_AUTHORITY_PRECHECK_BLOCKED")
                events.append(json.dumps(dict(timestamp_iso="2000-01-03T09:00:55+09:00",
                    data=dict(event_type="R5_STOCK_SIGNAL_FUNNEL", payload=payload))))
            (diagnostics / "program_events_001.jsonl").write_text("\n".join(events), encoding="utf-8")
            rows = [dict(timestamp="200001030900", open=60, close=70),
                    dict(timestamp="200001030901", open=100, close=101),
                    dict(timestamp="200001030903", open=101, close=110)]
            (capture / "000000.json").write_text(json.dumps(dict(
                symbol="000000", capture_complete=True, contains_rest_backfill=False,
                trading_date_kst=day.name, rows=rows)), encoding="utf-8")
            result = summarize(day)
            self.assertEqual((result["recovery_blocked_signals"], result["recovery_block_events"]), (1, 2))
            self.assertEqual(result["windows"][1]["mean_pct"], "1.0000")
            self.assertEqual(result["windows"][3]["missing"], 1)


if __name__ == "__main__":
    unittest.main()
