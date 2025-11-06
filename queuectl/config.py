# queuectl/config.py
from .db import get_config, set_config

def get_int_config(key: str, default: int, db_path: str = None) -> int:
    val = get_config(key, db_path or "queue.db")
    if val is None:
        return default
    try:
        return int(val)
    except ValueError:
        return default

def get_str_config(key: str, default: str, db_path: str = None) -> str:
    val = get_config(key, db_path or "queue.db")
    return val if val is not None else default

def set_kv(key: str, value: str, db_path: str = None) -> None:
    set_config(key, value, db_path or "queue.db")
