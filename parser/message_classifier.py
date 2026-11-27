"""Unified message classifier — single entry point for all parsing."""
from dataclasses import dataclass, field
from datetime import datetime
from .instruments import extract_inst
from .signals import (
    is_entry_signal, extract_direction, is_reentry, extract_tp_hits,
    is_sl_hit, extract_rr, extract_pips, is_management_msg, TPHit,
)


@dataclass
class EntrySignal:
    instrument: str
    direction: str  # LONG or SHORT
    is_reentry: bool
    has_chart: bool
    raw_text: str
    timestamp: datetime | None = None


@dataclass
class TPHitEvent:
    instrument: str | None
    hits: list[TPHit] = field(default_factory=list)
    raw_text: str = ''
    timestamp: datetime | None = None


@dataclass
class SLHitEvent:
    instrument: str | None
    raw_text: str = ''
    timestamp: datetime | None = None


@dataclass
class ManagementEvent:
    instrument: str | None
    action: str  # TRAIL_SL, PARTIAL_CLOSE, BREAKEVEN, STILL_RUNNING, HOLD, CLOSE_ALL
    raw_text: str = ''
    timestamp: datetime | None = None


def classify(
    text: str,
    timestamp: datetime | None = None,
    has_photo: bool = False,
) -> EntrySignal | TPHitEvent | SLHitEvent | ManagementEvent | None:
    """Classify a message into a signal event or None.

    Priority order: Entry > TP > SL > Management
    (a message can't be both an entry and a TP hit)
    """
    if not text or not text.strip():
        return None

    # 1. Entry signal (highest priority)
    if is_entry_signal(text):
        return EntrySignal(
            instrument=extract_inst(text),
            direction=extract_direction(text),
            is_reentry=is_reentry(text),
            has_chart=has_photo,
            raw_text=text,
            timestamp=timestamp,
        )

    # 2. TP hit
    tp_hits = extract_tp_hits(text)
    if tp_hits:
        return TPHitEvent(
            instrument=extract_inst(text),
            hits=tp_hits,
            raw_text=text,
            timestamp=timestamp,
        )

    # 3. SL hit
    if is_sl_hit(text):
        return SLHitEvent(
            instrument=extract_inst(text),
            raw_text=text,
            timestamp=timestamp,
        )

    # 4. Management message
    action = is_management_msg(text)
    if action:
        return ManagementEvent(
            instrument=extract_inst(text),
            action=action,
            raw_text=text,
            timestamp=timestamp,
        )

    return None
