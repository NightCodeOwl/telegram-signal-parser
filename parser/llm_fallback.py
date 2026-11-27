"""Claude fallback classifier for messages the regex rules can't place.

The regex classifier (message_classifier.classify) stays the primary path:
it's free, instant and deterministic. Only messages that it returns None for
*and* that still look trade-related are sent to Claude. Claude must answer
through a forced tool call (structured output), and its answer is validated
before it can touch the journal:

  * confidence below `min_confidence`   -> rejected
  * unknown / unsupported instrument     -> rejected
  * entry without a direction            -> rejected
  * TP hit without a sane TP level       -> rejected
  * unknown management action            -> rejected
  * API error / timeout / budget spent   -> rejected (fail closed)

Every call, accepted or not, is returned as an audit record so it can be
stored and reviewed (see scripts/eval_fallback.py).
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime

from .instruments import PIP_DIVISOR, norm_inst
from .message_classifier import EntrySignal, ManagementEvent, SLHitEvent, TPHitEvent
from .signals import TPHit, extract_pips, extract_rr

log = logging.getLogger(__name__)

DEFAULT_MODEL = 'claude-haiku-5-5'
SUPPORTED_INSTRUMENTS = sorted(PIP_DIVISOR)
MGMT_ACTIONS = ['TRAIL_SL', 'PARTIAL_CLOSE', 'BREAKEVEN', 'STILL_RUNNING', 'HOLD', 'CLOSE_ALL']
LABELS = ['entry', 'tp_hit', 'sl_hit', 'management', 'none']

# Cheap pre-filter: only spend an API call on messages that look trade-related.
_TRADE_HINT_RE = re.compile(
    r'\b(?:TP\d*|T\.P|SL|S\.L|ENTRY|ENTERY|BUY|SELL|LONG|SHORT|TARGET|PIPS?|'
    r'EXIT|CLOSE|HOLD|TRAIL|BREAKEVEN|RISK\s*FREE|RR|SWING|BOOK)\b',
    re.I,
)

SYSTEM_PROMPT = f"""You classify messages from a Forex/Crypto trading-signal Telegram channel.
The channel writes in loose, misspelled shorthand ("ENTERY FOR LONG", "PP SHORT", "C2C", "T.P 2 DONE").
A rule-based parser has already failed on this message, so it is likely phrased unusually.

Classify it as exactly one of:
- entry: opens a NEW trade (needs an instrument and a direction LONG/SHORT)
- tp_hit: reports one or more take-profit levels reached (TP1, 2nd target, "all targets" = 99)
- sl_hit: reports the stop-loss was hit
- management: instruction about an existing trade, one of {', '.join(MGMT_ACTIONS)}
- none: anything else (chatter, marketing, analysis, questions, results summaries)

Rules:
- instrument must be one of: {', '.join(SUPPORTED_INSTRUMENTS)} ("GOLD" = XAUUSD). Use null if none is named.
- Never guess. If the message is ambiguous, label it none or give low confidence.
- confidence is your probability (0-1) that the label AND fields are correct.
Always answer by calling the record_classification tool."""

CLASSIFY_TOOL = {
    'name': 'record_classification',
    'description': 'Record the classification of one trading-channel message.',
    'input_schema': {
        'type': 'object',
        'properties': {
            'label': {'type': 'string', 'enum': LABELS},
            'instrument': {'type': ['string', 'null'], 'description': 'Canonical symbol, e.g. XAUUSD'},
            'direction': {'type': ['string', 'null'], 'enum': ['LONG', 'SHORT', None]},
            'is_reentry': {'type': 'boolean'},
            'tp_levels': {'type': 'array', 'items': {'type': 'integer'},
                          'description': 'TP levels hit; 99 means all targets'},
            'management_action': {'type': ['string', 'null'], 'enum': MGMT_ACTIONS + [None]},
            'confidence': {'type': 'number', 'minimum': 0, 'maximum': 1},
            'reason': {'type': 'string', 'description': 'One short sentence'},
        },
        'required': ['label', 'confidence', 'reason'],
    },
}


@dataclass
class FallbackResult:
    event: EntrySignal | TPHitEvent | SLHitEvent | ManagementEvent | None
    audit: dict | None  # None when Claude was not called at all


def looks_trade_related(text: str) -> bool:
    return bool(text and len(text.strip()) >= 2 and _TRADE_HINT_RE.search(text))


class ClaudeFallback:
    def __init__(self, client, model: str = DEFAULT_MODEL, min_confidence: float = 0.8,
                 timeout_s: float = 10.0, max_calls_per_hour: int = 60):
        self.client = client
        self.model = model
        self.min_confidence = min_confidence
        self.timeout_s = timeout_s
        self.max_calls_per_hour = max_calls_per_hour
        self._calls: deque[float] = deque()

    @classmethod
    def from_config(cls, config: dict) -> 'ClaudeFallback | None':
        """Build from the [llm] section of config.toml; None if disabled."""
        cfg = config.get('llm', {})
        if not cfg.get('enabled', False):
            return None
        if not os.getenv('ANTHROPIC_API_KEY'):
            log.warning('[llm] enabled but ANTHROPIC_API_KEY is not set; fallback disabled')
            return None
        from anthropic import AsyncAnthropic
        return cls(
            AsyncAnthropic(),
            model=cfg.get('model', DEFAULT_MODEL),
            min_confidence=float(cfg.get('min_confidence', 0.8)),
            timeout_s=float(cfg.get('timeout_s', 10)),
            max_calls_per_hour=int(cfg.get('max_calls_per_hour', 60)),
        )

    # ── budget ───────────────────────────────────────────────────

    def _take_budget(self) -> bool:
        now = time.monotonic()
        while self._calls and now - self._calls[0] > 3600:
            self._calls.popleft()
        if len(self._calls) >= self.max_calls_per_hour:
            return False
        self._calls.append(now)
        return True

    # ── main entry point ─────────────────────────────────────────

    async def classify(self, text: str, timestamp: datetime | None = None,
                       has_photo: bool = False, force: bool = False) -> FallbackResult:
        """Classify a message the regex parser missed.

        force=True skips the trade-related pre-filter (used by the eval script).
        """
        if not force and not looks_trade_related(text):
            return FallbackResult(None, None)
        if not self._take_budget():
            log.info('Claude fallback hourly budget exhausted; skipping message')
            return FallbackResult(None, None)

        audit = {'model': self.model, 'accepted': False, 'label': None,
                 'confidence': None, 'reason': None, 'raw': None, 'error': None}
        try:
            resp = await self.client.messages.create(
                model=self.model,
                max_tokens=300,
                system=SYSTEM_PROMPT,
                tools=[CLASSIFY_TOOL],
                tool_choice={'type': 'tool', 'name': CLASSIFY_TOOL['name']},
                messages=[{'role': 'user', 'content': text[:2000]}],
                timeout=self.timeout_s,
            )
            data = next(b.input for b in resp.content if getattr(b, 'type', None) == 'tool_use')
        except Exception as exc:  # network, timeout, malformed response: fail closed
            audit['error'] = f'{type(exc).__name__}: {exc}'[:300]
            log.warning('Claude fallback failed: %s', audit['error'])
            return FallbackResult(None, audit)

        audit['raw'] = json.dumps(data)
        audit['label'] = data.get('label')
        audit['confidence'] = data.get('confidence')
        audit['reason'] = data.get('reason')

        event, why_rejected = self._to_event(data, text, timestamp, has_photo)
        if event is None:
            audit['error'] = why_rejected
        else:
            audit['accepted'] = True
        return FallbackResult(event, audit)

    # ── validation ───────────────────────────────────────────────

    def _to_event(self, d: dict, text: str, ts, has_photo):
        label = d.get('label')
        if label not in LABELS or label == 'none':
            return None, 'label none'
        try:
            conf = float(d.get('confidence', 0))
        except (TypeError, ValueError):
            return None, 'bad confidence'
        if conf < self.min_confidence:
            return None, f'confidence {conf:.2f} < {self.min_confidence}'

        inst = d.get('instrument')
        if inst:
            inst = norm_inst(inst)
            if inst not in PIP_DIVISOR:
                return None, f'unsupported instrument {inst}'

        if label == 'entry':
            direction = d.get('direction')
            if not inst or direction not in ('LONG', 'SHORT'):
                return None, 'entry missing instrument or direction'
            return EntrySignal(instrument=inst, direction=direction,
                               is_reentry=bool(d.get('is_reentry', False)),
                               has_chart=has_photo, raw_text=text, timestamp=ts), None

        if label == 'tp_hit':
            levels = sorted({int(x) for x in d.get('tp_levels') or []
                             if isinstance(x, (int, float)) and (1 <= x <= 10 or x == 99)})
            if not levels:
                return None, 'tp_hit without valid levels'
            rr, pips = extract_rr(text), extract_pips(text)
            hits = [TPHit(tp_level=lv, rr=rr, pips=pips) for lv in levels]
            return TPHitEvent(instrument=inst, hits=hits, raw_text=text, timestamp=ts), None

        if label == 'sl_hit':
            return SLHitEvent(instrument=inst, raw_text=text, timestamp=ts), None

        action = d.get('management_action')
        if action not in MGMT_ACTIONS:
            return None, f'unknown management action {action}'
        return ManagementEvent(instrument=inst, action=action, raw_text=text, timestamp=ts), None
