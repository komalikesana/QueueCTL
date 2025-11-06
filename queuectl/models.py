# queuectl/models.py
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

ISO_FMT = "%Y-%m-%dT%H:%M:%S.%fZ"


def utc_now_str() -> str:
    return datetime.utcnow().strftime(ISO_FMT)


@dataclass
class Job:
    id: str
    command: str
    state: str = "pending"  # pending, processing, completed, failed, dead
    attempts: int = 0
    max_retries: int = 3
    created_at: str = utc_now_str()
    updated_at: str = utc_now_str()
    run_after: str = utc_now_str()  # when this job is eligible to run
    last_error: Optional[str] = None
