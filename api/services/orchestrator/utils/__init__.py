"""
Dataclass serialization utilities for the MOAT Orchestrator.

Extracted from Orchestrator class — Phase Modularization (Feb 23 2026).
These are pure functions with zero state and belong at module level, not on a class.
"""
from datetime import datetime
from typing import Any, Dict


def dataclass_to_dict(obj) -> Dict:
    """
    Convert a dataclass instance to a JSON-serializable dict.
    Handles nested dataclasses, enums, lists, and datetimes recursively.
    """
    from dataclasses import is_dataclass, fields

    if is_dataclass(obj) and not isinstance(obj, type):
        result = {}
        for f in fields(obj):
            value = getattr(obj, f.name)
            result[f.name] = convert_value(value)
        return result
    return obj


def convert_value(value: Any) -> Any:
    """
    Convert a single value to a JSON-serializable format.
    Handles: None, Enum, dataclass, list, dict, datetime, and scalars.
    """
    from dataclasses import is_dataclass
    from enum import Enum

    if value is None:
        return None
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value) and not isinstance(value, type):
        return dataclass_to_dict(value)
    if isinstance(value, list):
        return [convert_value(v) for v in value]
    if isinstance(value, dict):
        return {k: convert_value(v) for k, v in value.items()}
    if isinstance(value, datetime):
        return value.isoformat()
    return value
