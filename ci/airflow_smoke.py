"""Run the two FMCG DAGs through the API of a local Airflow Compose stack."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


PROJECT_DIR = Path(__file__).resolve().parents[1]
BUILD = "fmcg_build_warehouse"
REPLAY = "fmcg_replay_daily_sales"


def request(base_url, path, *, token=None, method="GET", body=None, timeout=5):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()

    req = Request(f"{base_url}{path}", data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        detail = error.read().decode(errors="replace")
        raise RuntimeError(f"{method} {path}: HTTP {error.code}: {detail}") from error


def wait_for_dags(base_url):
    deadline = monotonic() + 180
    last_error = None
    while (remaining := deadline - monotonic()) > 0:
        try:
            token = request(base_url, "/auth/token", timeout=min(5, remaining))["access_token"]
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            dags = request(base_url, "/api/v2/dags", token=token, timeout=min(5, remaining))
            registered = {dag["dag_id"] for dag in dags["dags"]}
            if {BUILD, REPLAY} <= registered:
                return token
            last_error = f"Registered DAGs: {sorted(registered)}"
        except (URLError, TimeoutError, ConnectionError, RuntimeError) as error:
            last_error = str(error)
        sleep(min(2, max(0, deadline - monotonic())))
    raise TimeoutError(f"Airflow DAG registration timed out: {last_error}")


def run_dag(base_url, token, dag_id, conf):
    dag_path = f"/api/v2/dags/{dag_id}"
    request(base_url, dag_path, token=token, method="PATCH", body={"is_paused": False})
    run_id = f"ci_smoke_{uuid4().hex}"
    request(
        base_url, f"{dag_path}/dagRuns", token=token, method="POST",
        body={"dag_run_id": run_id, "logical_date": None, "conf": conf},
    )
    run_path = f"{dag_path}/dagRuns/{run_id}"
    print(f"Triggered {dag_id} ({run_id}).", flush=True)
    deadline = monotonic() + 120
    state = "unknown"
    try:
        while (remaining := deadline - monotonic()) > 0:
            state = request(base_url, run_path, token=token, timeout=min(5, remaining))["state"]
            if state == "success":
                print(f"{dag_id} succeeded.", flush=True)
                return
            if state == "failed":
                raise RuntimeError(f"{dag_id} failed")
            sleep(min(2, max(0, deadline - monotonic())))
        raise TimeoutError(f"{dag_id} timed out in state {state}")
    except Exception:
        try:
            response = request(base_url, f"{run_path}/taskInstances", token=token)
            for task in response["task_instances"]:
                print(f"{task['task_id']}: {task['state']}", file=sys.stderr)
        except Exception as error:
            print(f"Could not read task states: {error}", file=sys.stderr)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18082")
    parser.add_argument("--db-path", required=True, type=Path)
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")
    token = wait_for_dags(base_url)
    pool = request(base_url, "/api/v2/pools/duckdb_writer", token=token)
    if pool["slots"] != 1:
        raise AssertionError(f"Expected one duckdb_writer slot, got {pool['slots']}")

    for dag_id, conf in (
        (BUILD, {}),
        (REPLAY, {"start_date": "2018-01-05", "end_date": "2018-01-20"}),
    ):
        run_dag(base_url, token, dag_id, conf)
        subprocess.run(
            [sys.executable, str(PROJECT_DIR / "scripts/assert_ci_results.py"),
             "--db-path", str(args.db_path)],
            check=True,
        )


if __name__ == "__main__":
    main()
