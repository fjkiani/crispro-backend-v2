"""
api.services.triggers — Trigger Engine Package
================================================
Event-driven trigger system for automated resistance event detection and response.

Sub-modules:
  models         — TriggerResult, TriggerSeverity dataclasses
  trigger_engine — TriggerEngine class (condition evaluation + action dispatch)

Scaling notes:
  - To add a new action: add a `_handle_<name>` method in trigger_engine.py
    and register it in TriggerEngine._action_handlers dict.
  - To add a new trigger definition: add an entry to TriggerEngine._load_triggers().
  - To promote a stub action to live: implement the method body and add the
    downstream service call; the dispatch logic remains unchanged.

Current status: all action handlers are log-stub placeholders (see AUDIT in
ZO_CORE_DOCTRINE.mdc). Live downstream calls go through kill_chain_policy and
holistic_score_service instead.
"""

from .trigger_engine import TriggerEngine
from .models import TriggerResult, TriggerSeverity

__all__ = [
    "TriggerEngine",
    "TriggerResult",
    "TriggerSeverity",
]
