"""Verify that dbt replay restores only the selected days in a fixture warehouse."""

import argparse
from datetime import date
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import duckdb

from assert_ci_results import assert_rows


PROJECT_DIR = Path(__file__).resolve().parents[1]
START = date(2018, 1, 5)
END = date(2018, 1, 20)
OUTSIDE = date(2018, 2, 10)
DAILY_ROWS = """
    select SalesDay, total_transactions, total_quantity, total_revenue, total_customers
    from intermediate.int_sales_daily
    order by SalesDay
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", required=True, type=Path)
    args = parser.parse_args()
    source = args.db_path.resolve()

    with tempfile.TemporaryDirectory(prefix="fmcg-replay-") as directory:
        # DuckDB derives the catalog name from the filename.
        database = Path(directory) / source.name
        shutil.copyfile(source, database)
        with duckdb.connect(str(database)) as con:
            original = con.execute(DAILY_ROWS).fetchall()
            days = {row[0] for row in original}
            if not {START, END, OUTSIDE} <= days:
                raise AssertionError("Fixture is missing required replay test dates")
            con.execute(
                """
                update intermediate.int_sales_daily
                set total_transactions = total_transactions + 100
                where SalesDay in (?, ?)
                """,
                [START, OUTSIDE],
            )

        expected = [
            (row[0], row[1] + 100, *row[2:]) if row[0] == OUTSIDE else row
            for row in original
        ]
        replay_args = json.dumps({"start_date": START.isoformat(), "end_date": END.isoformat()})
        for attempt in (1, 2):
            subprocess.run(
                ["dbt", "run-operation", "replay_daily_sales", "--args", replay_args,
                 "--profiles-dir", str(PROJECT_DIR / "ci")],
                cwd=PROJECT_DIR,
                env={**os.environ, "FMCG_DB_PATH": str(database)},
                check=True,
            )
            with duckdb.connect(str(database), read_only=True) as con:
                assert_rows(con, DAILY_ROWS, expected, f"daily rows after replay {attempt}")

    print("Both replays restored the selected range and preserved every outside row.")


if __name__ == "__main__":
    main()
