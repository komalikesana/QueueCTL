# queuectl/cli.py
import argparse
import json
import sys
import uuid
from typing import Any, Dict

from .db import (
    DB_PATH,
    init_db,
    enqueue_job,
    list_jobs_by_state,
    get_job,
    get_summary,
    get_workers,
    set_config,
    get_config,
)
from .models import Job, utc_now_str
from .worker import start_workers


def cmd_enqueue(args: argparse.Namespace) -> None:
    try:
        data: Dict[str, Any] = json.loads(args.job_json)
    except json.JSONDecodeError as e:
        print(f"Invalid JSON: {e}", file=sys.stderr)
        sys.exit(1)

    job_id = data.get("id") or str(uuid.uuid4())
    command = data.get("command")
    if not command:
        print("Job must include 'command'", file=sys.stderr)
        sys.exit(1)

    max_retries = int(data.get("max_retries", get_config("max_retries") or 3))
    now = utc_now_str()
    job = Job(
        id=job_id,
        command=command,
        state="pending",
        attempts=0,
        max_retries=max_retries,
        created_at=now,
        updated_at=now,
        run_after=now,
    )
    enqueue_job(job)
    print(f"Enqueued job {job.id} with command: {job.command}")


def cmd_worker_start(args: argparse.Namespace) -> None:
    # Clear shutdown flag
    set_config("shutdown", "0")
    count = args.count or 1
    start_workers(count)


def cmd_worker_stop(_args: argparse.Namespace) -> None:
    set_config("shutdown", "1")
    print("Signalled workers to stop (shutdown=1). They will exit after finishing current job.")


def cmd_status(_args: argparse.Namespace) -> None:
    summary = get_summary()
    workers = get_workers()
    print("Job Summary:")
    for state in ["pending", "processing", "failed", "completed", "dead"]:
        print(f"  {state:10}: {summary.get(state, 0)}")
    active_workers = [w for w in workers if w["active"] == 1]
    print(f"\nWorkers: total={len(workers)}, active={len(active_workers)}")
    for w in workers:
        flag = "ACTIVE" if w["active"] == 1 else "INACTIVE"
        print(
            f"  {w['id']}: {w['name']} [{flag}] started={w['started_at']} last_seen={w['last_seen_at']}"
        )


def cmd_list(args: argparse.Namespace) -> None:
    rows = list_jobs_by_state(args.state, limit=args.limit)
    if not rows:
        print("No jobs found.")
        return
    for r in rows:
        print(
            f"{r['id']} | {r['state']} | attempts={r['attempts']}/{r['max_retries']} | "
            f"run_after={r['run_after']} | cmd={r['command']}"
        )


def cmd_dlq_list(_args: argparse.Namespace) -> None:
    rows = list_jobs_by_state("dead", limit=100)
    if not rows:
        print("DLQ is empty.")
        return
    for r in rows:
        print(
            f"{r['id']} | attempts={r['attempts']}/{r['max_retries']} | "
            f"last_error={r['last_error']}"
        )


def cmd_dlq_retry(args: argparse.Namespace) -> None:
    job_id = args.job_id
    r = get_job(job_id)
    if not r:
        print(f"Job {job_id} not found.", file=sys.stderr)
        sys.exit(1)
    if r["state"] != "dead":
        print(f"Job {job_id} is not in DLQ (state={r['state']}).", file=sys.stderr)
        sys.exit(1)

    # Reset job for retry
    now = utc_now_str()
    with open(DB_PATH, "rb"):  # just to ensure file exists; no-op logically
        pass
    # Reuse update_job_state via db
    from .db import update_job_state  # local import to avoid circular

    update_job_state(
        job_id,
        state="pending",
        attempts=0,
        run_after=now,
        last_error=None,
        worker_name=None,
    )
    print(f"Job {job_id} moved from DLQ back to pending.")


def cmd_config_set(args: argparse.Namespace) -> None:
    key = args.key
    value = args.value
    if key not in ("max_retries", "backoff_base", "shutdown"):
        print("Allowed keys: max_retries, backoff_base, shutdown", file=sys.stderr)
    set_config(key, value)
    print(f"Config {key} set to {value}")


def cmd_config_get(args: argparse.Namespace) -> None:
    val = get_config(args.key)
    if val is None:
        print(f"{args.key} is not set")
    else:
        print(f"{args.key} = {val}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="queuectl",
        description="CLI-based background job queue system",
    )
    parser.add_argument(
        "--db",
        default=DB_PATH,
        help=f"Path to SQLite database file (default: {DB_PATH})",
    )
    subparsers = parser.add_subparsers(dest="command")

    # enqueue
    p_enqueue = subparsers.add_parser("enqueue", help="Enqueue a new job")
    p_enqueue.add_argument("job_json", help="Job JSON string")
    p_enqueue.set_defaults(func=cmd_enqueue)

    # worker
    p_worker = subparsers.add_parser("worker", help="Manage workers")
    worker_sub = p_worker.add_subparsers(dest="worker_cmd")

    p_worker_start = worker_sub.add_parser("start", help="Start worker(s)")
    p_worker_start.add_argument(
        "--count",
        type=int,
        default=1,
        help="Number of workers to start (default: 1)",
    )
    p_worker_start.set_defaults(func=cmd_worker_start)

    p_worker_stop = worker_sub.add_parser("stop", help="Signal workers to stop")
    p_worker_stop.set_defaults(func=cmd_worker_stop)

    # status
    p_status = subparsers.add_parser("status", help="Show job and worker status")
    p_status.set_defaults(func=cmd_status)

    # list
    p_list = subparsers.add_parser("list", help="List jobs by state")
    p_list.add_argument(
        "--state",
        choices=["pending", "processing", "completed", "failed", "dead"],
        help="Filter by job state",
    )
    p_list.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Max jobs to list (default: 50)",
    )
    p_list.set_defaults(func=cmd_list)

    # dlq
    p_dlq = subparsers.add_parser("dlq", help="Dead Letter Queue operations")
    dlq_sub = p_dlq.add_subparsers(dest="dlq_cmd")

    p_dlq_list = dlq_sub.add_parser("list", help="List DLQ jobs")
    p_dlq_list.set_defaults(func=cmd_dlq_list)

    p_dlq_retry = dlq_sub.add_parser("retry", help="Retry a DLQ job by id")
    p_dlq_retry.add_argument("job_id", help="Job ID to retry from DLQ")
    p_dlq_retry.set_defaults(func=cmd_dlq_retry)

    # config
    p_config = subparsers.add_parser("config", help="Manage configuration")
    cfg_sub = p_config.add_subparsers(dest="cfg_cmd")

    p_cfg_set = cfg_sub.add_parser("set", help="Set config value")
    p_cfg_set.add_argument("key", help="Config key")
    p_cfg_set.add_argument("value", help="Config value")
    p_cfg_set.set_defaults(func=cmd_config_set)

    p_cfg_get = cfg_sub.add_parser("get", help="Get config value")
    p_cfg_get.add_argument("key", help="Config key")
    p_cfg_get.set_defaults(func=cmd_config_get)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    # Global init
    global DB_PATH
    DB_PATH = args.db
    init_db(DB_PATH)

    if not hasattr(args, "func"):
        parser.print_help()
        sys.exit(1)

    args.func(args)


if __name__ == "__main__":
    main()
