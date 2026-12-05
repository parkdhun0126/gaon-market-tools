"""Summarize signals and forward returns from an extracted, private DEMO day.

Usage: python replay_signal_windows.py path/to/YYYY-MM-DD
Python 3.10+. Prints aggregates only. Reads local files, makes no network calls.
"""
import argparse
import json
import sqlite3
from contextlib import closing
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from statistics import mean, median

KST = timezone(timedelta(hours=9))
WINDOWS = (1, 3, 5, 10)


def log_events(day):
    for path in sorted((day / "DIAGNOSTICS").glob("program_events_*.jsonl")):
        with path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                row = json.loads(line)
                event = row["data"]
                if event.get("event_type") != "R5_STOCK_SIGNAL_FUNNEL":
                    continue
                yield row["timestamp_iso"], event["payload"]


def snapshot_events(day, database):
    start = datetime.strptime(day.name, "%Y-%m-%d").replace(tzinfo=KST).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        rows = con.execute(
            "SELECT timestamp_iso, payload_json FROM system_events WHERE timestamp_iso >= ? "
            "AND timestamp_iso < ? AND event_type = ? ORDER BY id",
            (start.isoformat(), end.isoformat(), "R5_STOCK_SIGNAL_FUNNEL"),
        )
        for clock, payload in rows:
            yield clock, json.loads(payload)


def read_signals(day, database=None):
    signals, endings = {}, {}
    blocked_ids = set()
    attempts = 0
    stream = log_events(day) if database is None else snapshot_events(day, database)
    for clock, data in stream:
        key = data.get("signal_opportunity_id") or data.get("opportunity_id")
        stage = data["stage"]
        if stage == "FIRST_BUY_SIGNAL":
            if not key or key in signals:
                raise ValueError("Missing or duplicate original signal")
            stamp = datetime.fromisoformat(clock)
            if stamp.tzinfo is None:
                raise ValueError("Missing time zone")
            signals[key] = (stamp.astimezone(KST), data["symbol"])
        elif stage == "ENTRY_INTENT_CANCELLED":
            if not key or key in endings:
                raise ValueError("Missing or duplicate cancellation identity")
            endings[key] = data["reason"]
        elif stage == "ORDER_AUTHORITY_PRECHECK_BLOCKED" and data.get("blockers") == ["ORDER_RECOVERY_PENDING"]:
            attempts += 1
            blocked_ids.add(key)
    if not signals or not blocked_ids <= signals.keys():
        raise ValueError("Incomplete signal linkage")
    return signals, endings, blocked_ids, attempts


def read_bars(day):
    bars = {}
    for path in (day / "BACKTEST" / "WS_OBSERVED").glob("*/*.json"):
        if not path.stem.isdigit():
            continue
        dataset = json.loads(path.read_text(encoding="utf-8-sig"))
        symbol = dataset["symbol"]
        if (symbol in bars or not dataset["capture_complete"] or dataset["contains_rest_backfill"]
                or dataset["trading_date_kst"] != day.name):
            raise ValueError("Expected one completed observed capture per symbol for this date")
        minutes = {}
        for row in dataset["rows"]:
            stamp = datetime.strptime(row["timestamp"], "%Y%m%d%H%M").replace(tzinfo=KST)
            if stamp in minutes or stamp.date().isoformat() != day.name:
                raise ValueError("Duplicate minute or unexpected session date")
            minutes[stamp] = row
        bars[symbol] = minutes
    return bars


def summarize(day, database=None):
    signals, endings, blocked, attempts = read_signals(day, database)
    bars = read_bars(day)
    outcomes = Counter(endings.get(k, "NO_CANCELLATION_RECORDED") for k in signals)
    result = {"original_signals": len(signals), "cancellation_reasons": dict(outcomes),
              "recovery_blocked_signals": len(blocked), "recovery_block_events": attempts,
              "windows": {}}
    for length in WINDOWS:
        returns = []
        for key in blocked:
            stamp, symbol = signals[key]
            entry = stamp.replace(second=0, microsecond=0) + timedelta(minutes=1)
            minutes = bars.get(symbol, {})
            window = [minutes.get(entry + timedelta(minutes=i)) for i in range(length)]
            if None in window:
                continue
            start = Decimal(str(window[0]["open"]))
            end = Decimal(str(window[-1]["close"]))
            returns.append((end / start - 1) * 100)
        result["windows"][length] = {
            "complete": len(returns), "missing": len(blocked) - len(returns),
            "up": sum(x > 0 for x in returns), "flat": returns.count(0),
            "down": sum(x < 0 for x in returns),
            "mean_pct": str(round(mean(returns), 4)) if returns else None,
            "median_pct": str(round(median(returns), 4)) if returns else None,
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day", type=Path)
    parser.add_argument("--sqlite", type=Path, help="read signals from a local SQLite snapshot with UTC timestamps")
    args = parser.parse_args()
    print(json.dumps(summarize(args.day, args.sqlite), indent=2))
