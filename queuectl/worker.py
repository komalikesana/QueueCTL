# queuectl/worker.py
import os
import socket
import subprocess
import time
from datetime import datetime, timedelta
from multiprocessing import Process
from typing import List

from .db import (
    DB_PATH,
    get_next_runnable_job,
    register_worker,
    update_worker_heartbeat,
    deactivate_worker,
    update_job_state,
    get_config,
)
from .config import get_int_config


def _compute_backoff_delay(base: int, attempts: int) -> int:
    # delay = base ^ attempts
    # attempts starts at 1 for first failure
    return base ** attempts


def worker_loop(db_path: str = DB_PATH, poll_interval: float = 1.0) -> None:
    hostname = socket.gethostname()
    name = f"{hostname}-{os.getpid()}"
    worker_id = register_worker(name, db_path)
    try:
        while True:
            # Check global shutdown flag
            shutdown_flag = get_config("shutdown", db_path)
            if shutdown_flag == "1":
                break

            update_worker_heartbeat(worker_id, db_path)

            now_iso = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            job_row = get_next_runnable_job(now_iso, db_path)
            if not job_row:
                time.sleep(poll_interval)
                continue

            job_id = job_row["id"]
            cmd = job_row["command"]
            attempts = job_row["attempts"]
            max_retries = job_row["max_retries"]

            try:
                # Run command
                result = subprocess.run(
                    cmd,
                    shell=True,
                    capture_output=True,
                    text=True,
                )
                if result.returncode == 0:
                    # Success
                    update_job_state(
                        job_id,
                        "completed",
                        attempts=attempts + 1,
                        last_error=None,
                        worker_name=name,
                        db_path=db_path,
                    )
                else:
                    # Failure: retry or DLQ
                    attempts += 1
                    backoff_base = get_int_config("backoff_base", 2, db_path)
                    if attempts >= max_retries:
                        # Move to DLQ
                        update_job_state(
                            job_id,
                            "dead",
                            attempts=attempts,
                            last_error=result.stderr[:500],
                            worker_name=name,
                            db_path=db_path,
                        )
                    else:
                        delay = _compute_backoff_delay(backoff_base, attempts)
                        run_after = datetime.utcnow() + timedelta(seconds=delay)
                        run_after_str = run_after.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                        update_job_state(
                            job_id,
                            "failed",
                            attempts=attempts,
                            run_after=run_after_str,
                            last_error=result.stderr[:500],
                            worker_name=name,
                            db_path=db_path,
                        )
            except Exception as e:  # noqa: BLE001
                attempts += 1
                backoff_base = get_int_config("backoff_base", 2, db_path)
                if attempts >= max_retries:
                    update_job_state(
                        job_id,
                        "dead",
                        attempts=attempts,
                        last_error=str(e)[:500],
                        worker_name=name,
                        db_path=db_path,
                    )
                else:
                    delay = _compute_backoff_delay(backoff_base, attempts)
                    run_after = datetime.utcnow() + timedelta(seconds=delay)
                    run_after_str = run_after.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                    update_job_state(
                        job_id,
                        "failed",
                        attempts=attempts,
                        run_after=run_after_str,
                        last_error=str(e)[:500],
                        worker_name=name,
                        db_path=db_path,
                    )
    finally:
        deactivate_worker(worker_id, db_path)


def start_workers(count: int, db_path: str = DB_PATH) -> None:
    procs: List[Process] = []
    for _ in range(count):
        p = Process(target=worker_loop, kwargs={"db_path": db_path})
        p.start()
        procs.append(p)
    print(f"Started {count} worker(s). PIDs: {[p.pid for p in procs]}")
    # We do not join here so CLI returns immediately.
    # Workers will keep running in the background.
