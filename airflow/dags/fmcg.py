"""Build the FMCG warehouse and replay a range of historical sales days."""

import hashlib
import json
import os
from datetime import timedelta
from pathlib import Path
import shutil
import subprocess

from airflow.sdk import dag, get_current_context, Param, task


PROJECT = Path("/opt/fmcg/project")
PYTHON = "/home/airflow/fmcg-venv/bin/python"
DBT = "/home/airflow/fmcg-venv/bin/dbt"
WAREHOUSE = Path("/warehouse")
PUBLISHED_DB = WAREHOUSE / "fmcg.duckdb"
WRITER_POOL = "duckdb_writer"
RETRY_OPTIONS = {"retries": 2, "retry_delay": timedelta(seconds=30)}


def run_directory():
    context = get_current_context()
    run_key = hashlib.sha256(context["run_id"].encode()).hexdigest()
    directory = WAREHOUSE / context["dag"].dag_id / run_key
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def run_dbt(database, *command):
    work = run_directory()
    env = {
        **os.environ,
        "FMCG_DB_PATH": str(database),
        "DBT_LOG_PATH": str(work / "logs"),
        "DBT_TARGET_PATH": str(work / "target"),
        "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
    }
    subprocess.run(
        [DBT, *command, "--project-dir", str(PROJECT), "--profiles-dir", str(PROJECT / "ci")],
        cwd=work,
        env=env,
        check=True,
    )


@dag(schedule=None, catchup=False, max_active_runs=1, tags=["fmcg", "warehouse"])
def fmcg_build_warehouse():
    @task
    def load_raw():
        database = run_directory() / "fmcg.duckdb"
        subprocess.run(
            [
                PYTHON, str(PROJECT / "scripts/load_raw.py"),
                "--csv-dir", "/dataset", "--db-path", str(database),
            ],
            check=True,
        )

    @task
    def dbt_build():
        run_dbt(run_directory() / "fmcg.duckdb", "build")

    @task
    def validate_warehouse():
        subprocess.run(
            [
                PYTHON, str(PROJECT / "scripts/validate_warehouse.py"),
                "--db-path", str(run_directory() / "fmcg.duckdb"),
            ],
            check=True,
        )

    @task(pool=WRITER_POOL, **RETRY_OPTIONS)
    def publish_warehouse():
        work = run_directory()
        database = work / "fmcg.duckdb"
        # A WAL must stay with its own database. Publish only checkpointed files.
        if any(path.with_suffix(".duckdb.wal").exists() for path in (database, PUBLISHED_DB)):
            raise RuntimeError("A warehouse has an outstanding DuckDB WAL")
        candidate = work / "publish.duckdb"
        shutil.copyfile(database, candidate)
        with candidate.open("r+b") as file:
            os.fsync(file.fileno())
        os.replace(candidate, PUBLISHED_DB)
        print(f"Published {PUBLISHED_DB}")

    load_raw() >> dbt_build() >> validate_warehouse() >> publish_warehouse()


@dag(
    schedule=None,
    catchup=False,
    max_active_runs=1,
    params={
        "start_date": Param(type="string", format="date"),
        "end_date": Param(type="string", format="date"),
    },
    tags=["fmcg", "replay"],
)
def fmcg_replay_daily_sales():
    @task(pool=WRITER_POOL)
    def validate_range():
        params = get_current_context()["params"]
        subprocess.run(
            [
                PYTHON, str(PROJECT / "scripts/validate_replay_range.py"),
                str(PUBLISHED_DB), params["start_date"], params["end_date"],
            ],
            check=True,
        )

    @task(pool=WRITER_POOL, **RETRY_OPTIONS)
    def recompute_daily_sales():
        if not PUBLISHED_DB.is_file():
            raise FileNotFoundError("Run fmcg_build_warehouse before replaying sales")
        params = get_current_context()["params"]
        arguments = json.dumps({name: params[name] for name in ("start_date", "end_date")})
        run_dbt(PUBLISHED_DB, "run-operation", "replay_daily_sales", "--args", arguments)

    validate_range() >> recompute_daily_sales()


fmcg_build_warehouse()
fmcg_replay_daily_sales()
