# QueueCTL – CLI-Based Background Job Queue System


## Overview

QueueCTL is a *CLI-based background job queue system* built in *Python* that allows users to enqueue shell-command jobs, execute them using multiple worker processes, retry failures automatically with exponential backoff, and maintain a *Dead Letter Queue (DLQ)* for jobs that fail permanently.  
It uses *SQLite* for persistent storage so all jobs and states survive application restarts.

---

## Tech Stack

| Component | Technology |
|------------|-------------|
| Language | Python 3.10+ |
| Database | SQLite |
| Concurrency | multiprocessing |
| CLI Framework | argparse |
| Job Execution | subprocess |
| Dependencies | Python Standard Library only |

---

## Features

- Enqueue shell command jobs
- Run multiple worker processes in parallel
- Automatic retry with exponential backoff
- Dead Letter Queue (DLQ) for failed jobs
- Persistent storage across restarts
- Configurable retry and backoff values
- Graceful worker shutdown via CLI

---

## Project Structure


flam_assignment/
├── queuectl/
│   ├── __init__.py
│   ├── cli.py          # CLI interface
│   ├── db.py           # SQLite database logic
│   ├── models.py       # Job data model
│   ├── worker.py       # Worker loop, retry & backoff
│   ├── config.py       # Config helpers
└── README.md


A database file queue.db is automatically created when you first run the CLI.

---

## Setup & Execution

### 1. Create and activate a virtual environment

#### Windows PowerShell
bash
python -m venv .venv
.venv\Scripts\activate


#### Git Bash / Linux / macOS
bash
python -m venv .venv
source .venv/Scripts/activate


### 2. Initialize the database
bash
python -m queuectl.cli status


### 3. Enqueue some jobs
bash
python -m queuectl.cli enqueue '{"id":"job1","command":"echo Hello QueueCTL"}'
python -m queuectl.cli enqueue '{"id":"job2","command":"sleep 2 && echo Job Done"}'
python -m queuectl.cli enqueue '{"id":"badjob","command":"not_a_real_command"}'


💡 PowerShell users must escape quotes:
powershell
python -m queuectl.cli enqueue '{\"id\":\"job1\",\"command\":\"echo Hello QueueCTL\"}'


### 4. Start workers
bash
python -m queuectl.cli worker start --count 2

Workers will begin processing queued jobs in parallel.

### 5. Check status
bash
python -m queuectl.cli status


Example output:

Job Summary:
  pending   : 0
  processing: 0
  failed    : 0
  completed : 2
  dead      : 1

Workers: total=2, active=2


### 6. Check the Dead Letter Queue (DLQ)
bash
python -m queuectl.cli dlq list


### 7. Retry a failed job
bash
python -m queuectl.cli dlq retry badjob


### 8. Gracefully stop all workers
bash
python -m queuectl.cli worker stop


---

## Job Lifecycle

| State | Description |
|--------|-------------|
| pending | Waiting to be picked by a worker |
| processing | Currently executing |
| completed | Successfully executed |
| failed | Temporarily failed (will retry) |
| dead | Permanently failed (moved to DLQ) |

---

## Retry & Backoff

Failed jobs retry automatically using exponential backoff:

delay_seconds = (backoff_base) ^ attempts

Example: backoff_base=2, attempts=2 → delay = 4 seconds.  
Jobs that exceed max_retries are marked as dead.

---

## Architecture Summary

- *SQLite* stores jobs, workers, and configuration.
- *Workers* (via multiprocessing.Process) pick up jobs atomically using database locking.
- *subprocess.run()* executes commands; exit codes determine success/failure.
- *Configurable retry policy* and *graceful shutdown* are controlled via CLI commands.

---

## Testing Examples

bash
# Enqueue test jobs
python -m queuectl.cli enqueue '{"id":"job_hello","command":"echo Hello World"}'
python -m queuectl.cli enqueue '{"id":"job_sleep","command":"sleep 3 && echo Slept"}'
python -m queuectl.cli enqueue '{"id":"job_fail","command":"not_a_real_command"}'

# Start workers
python -m queuectl.cli worker start --count 2

# Check status
python -m queuectl.cli status

# List DLQ
python -m queuectl.cli dlq list

# Retry failed job
python -m queuectl.cli dlq retry job_fail

# Stop workers
python -m queuectl.cli worker stop


---

## Configuration Management

Change system behavior using:
bash
python -m queuectl.cli config set max_retries 3
python -m queuectl.cli config set backoff_base 2


View current values:
bash
python -m queuectl.cli config get max_retries
python -m queuectl.cli config get backoff_base


---

## Future Enhancements

- Job timeout and cancellation
- Job priority queues
- Scheduled job execution (run_at field)
- Execution output logging
- Monitoring dashboard with job metrics

---

*Project Summary:*  
A fully functional *Python-based background job queue* system with CLI commands for job management, retry handling, DLQ, and persistence using SQLite.  
This project demonstrates backend system design, concurrency handling, data persistence, and CLI development skills effectively.