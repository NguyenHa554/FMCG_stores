"""Validate an inclusive replay range against the published sales history."""

import argparse
from datetime import date
from pathlib import Path

import duckdb


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db_path", type=Path)
    parser.add_argument("start_date", type=date.fromisoformat)
    parser.add_argument("end_date", type=date.fromisoformat)
    args = parser.parse_args()
    if args.start_date > args.end_date:
        parser.error("start_date must be on or before end_date")
    if not args.db_path.is_file():
        parser.error("Published warehouse is missing. Run fmcg_build_warehouse first.")

    with duckdb.connect(str(args.db_path), read_only=True) as con:
        first_day, last_day = con.execute(
            "select cast(min(SalesDate) as date), cast(max(SalesDate) as date) "
            "from intermediate.int_sales_metrics"
        ).fetchone()
    if first_day is None:
        parser.error("The published warehouse contains no dated sales")
    if not first_day <= args.start_date <= args.end_date <= last_day:
        parser.error(f"Replay dates must be within {first_day} through {last_day}")
    print(f"Validated replay from {args.start_date} through {args.end_date}")


if __name__ == "__main__":
    main()
