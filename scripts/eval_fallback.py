#!/usr/bin/env python3
"""Run the Claude fallback over messages the regex classifier left unclassified.

Use it to measure what the fallback would add before turning it on live, and
to find phrasings worth promoting into regex rules.

  python scripts/eval_fallback.py                 # 50 most recent trade-like misses
  python scripts/eval_fallback.py --limit 200 --save
  python scripts/eval_fallback.py --all           # include messages the pre-filter skips

Needs ANTHROPIC_API_KEY in .env and a trade_journal.db (run --backfill first).
"""
import argparse
import asyncio
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from db.database import Database
from parser.llm_fallback import DEFAULT_MODEL, ClaudeFallback, looks_trade_related


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=50)
    ap.add_argument('--model', default=DEFAULT_MODEL)
    ap.add_argument('--min-confidence', type=float, default=0.8)
    ap.add_argument('--all', action='store_true', help='skip the trade-related pre-filter')
    ap.add_argument('--save', action='store_true', help='write results to llm_classifications')
    ap.add_argument('--db', default='trade_journal.db')
    args = ap.parse_args()

    load_dotenv()
    if not os.getenv('ANTHROPIC_API_KEY'):
        sys.exit('Set ANTHROPIC_API_KEY in .env first.')

    from anthropic import AsyncAnthropic
    fb = ClaudeFallback(AsyncAnthropic(), model=args.model,
                        min_confidence=args.min_confidence, max_calls_per_hour=10_000)
    console = Console()
    db = await Database.create(args.db)
    try:
        rows = await db.get_unclassified_messages(limit=5000)
        if not args.all:
            rows = [r for r in rows if looks_trade_related(r['text'])]
        rows = rows[:args.limit]
        console.print(f'Evaluating {len(rows)} unclassified messages with {args.model}...\n')

        table = Table(show_lines=True)
        for col in ('msg', 'text', 'label', 'conf', 'accepted', 'reason / rejection'):
            table.add_column(col, overflow='fold')
        labels, accepted, errors = Counter(), 0, 0

        for r in rows:
            res = await fb.classify(r['text'], has_photo=bool(r['has_photo']), force=True)
            a = res.audit or {}
            labels[a.get('label') or 'error'] += 1
            accepted += bool(a.get('accepted'))
            errors += bool(a.get('error')) and a.get('label') is None
            table.add_row(str(r['msg_id']), r['text'][:120], str(a.get('label')),
                          f"{a['confidence']:.2f}" if a.get('confidence') is not None else '-',
                          'yes' if a.get('accepted') else 'no',
                          a.get('error') or a.get('reason') or '')
            if args.save and a:
                await db.insert_llm_classification(r['msg_id'], a)

        console.print(table)
        console.print(f'\nLabels: {dict(labels)}')
        console.print(f'Accepted into journal: {accepted}/{len(rows)}   API errors: {errors}')
    finally:
        await db.close()


if __name__ == '__main__':
    asyncio.run(main())
