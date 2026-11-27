"""Tests for the Claude fallback classifier, using a fake Anthropic client."""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from parser.llm_fallback import ClaudeFallback, looks_trade_related
from parser.message_classifier import (
    EntrySignal, ManagementEvent, SLHitEvent, TPHitEvent, classify,
)


class FakeMessages:
    def __init__(self, payload=None, exc=None):
        self.payload, self.exc, self.calls = payload, exc, []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.exc:
            raise self.exc
        return SimpleNamespace(content=[SimpleNamespace(type='tool_use', input=self.payload)])


def make(payload=None, exc=None, **kw):
    msgs = FakeMessages(payload, exc)
    return ClaudeFallback(SimpleNamespace(messages=msgs), **kw), msgs


def run(coro):
    return asyncio.run(coro)


def test_prefilter_skips_chatter_without_calling_api():
    fb, msgs = make({'label': 'none', 'confidence': 1, 'reason': ''})
    res = run(fb.classify('Good morning everyone, have a great week!'))
    assert res.event is None and res.audit is None and msgs.calls == []


def test_prefilter_matches_trade_words():
    assert looks_trade_related('SL moved to entry')
    assert looks_trade_related('T.P 2 done')


def test_accepts_confident_entry_and_forces_tool_call():
    fb, msgs = make({'label': 'entry', 'instrument': 'gold', 'direction': 'LONG',
                     'is_reentry': False, 'confidence': 0.93, 'reason': 'buy gold'})
    res = run(fb.classify('GOLD BUYY NOW SL 2310', has_photo=True))
    assert isinstance(res.event, EntrySignal)
    assert res.event.instrument == 'XAUUSD' and res.event.direction == 'LONG'
    assert res.event.has_chart is True
    assert res.audit['accepted'] is True
    assert msgs.calls[0]['tool_choice'] == {'type': 'tool', 'name': 'record_classification'}


def test_rejects_low_confidence():
    fb, _ = make({'label': 'entry', 'instrument': 'XAUUSD', 'direction': 'SHORT',
                  'confidence': 0.55, 'reason': 'maybe'})
    res = run(fb.classify('gold sell maybe?'))
    assert res.event is None and res.audit['accepted'] is False
    assert 'confidence' in res.audit['error']


def test_rejects_unsupported_instrument():
    fb, _ = make({'label': 'entry', 'instrument': 'TSLA', 'direction': 'LONG',
                  'confidence': 0.99, 'reason': ''})
    res = run(fb.classify('TSLA BUY now'))
    assert res.event is None and 'unsupported instrument' in res.audit['error']


def test_rejects_entry_without_direction():
    fb, _ = make({'label': 'entry', 'instrument': 'EURUSD', 'direction': None,
                  'confidence': 0.95, 'reason': ''})
    assert run(fb.classify('EURUSD entry soon')).event is None


def test_tp_hit_filters_bad_levels_and_keeps_rr():
    fb, _ = make({'label': 'tp_hit', 'instrument': 'XAUUSD', 'tp_levels': [2, 0, 57, 99],
                  'confidence': 0.9, 'reason': ''})
    res = run(fb.classify('gold second target smashed 1:4 💥'))
    assert isinstance(res.event, TPHitEvent)
    assert [h.tp_level for h in res.event.hits] == [2, 99]
    assert res.event.hits[0].rr == 4.0


def test_sl_and_management():
    fb, _ = make({'label': 'sl_hit', 'instrument': None, 'confidence': 0.9, 'reason': ''})
    assert isinstance(run(fb.classify('stopped out on this one, SL')).event, SLHitEvent)
    fb, _ = make({'label': 'management', 'management_action': 'BREAKEVEN',
                  'instrument': 'GBPJPY', 'confidence': 0.9, 'reason': ''})
    ev = run(fb.classify('GBPJPY put SL at entry, trade is risk free')).event
    assert isinstance(ev, ManagementEvent) and ev.action == 'BREAKEVEN'
    fb, _ = make({'label': 'management', 'management_action': 'DOUBLE_DOWN',
                  'confidence': 0.99, 'reason': ''})
    assert run(fb.classify('add more on the dip, hold')).event is None


def test_api_error_fails_closed():
    fb, _ = make(exc=TimeoutError('slow'))
    res = run(fb.classify('XAUUSD sell entry'))
    assert res.event is None and 'TimeoutError' in res.audit['error']


def test_hourly_budget():
    fb, msgs = make({'label': 'none', 'confidence': 1, 'reason': ''}, max_calls_per_hour=2)
    for _ in range(3):
        run(fb.classify('TP hit?'))
    assert len(msgs.calls) == 2


def test_regex_path_untouched():
    assert isinstance(classify('GOLD FOR LONG'), EntrySignal)
    assert isinstance(classify('TP2 HIT'), TPHitEvent)
