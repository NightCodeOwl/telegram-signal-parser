"""Export trade journal to CSV and JSON."""
import csv
import json
import os
from datetime import datetime
from db.database import Database


async def export_csv(db: Database, path: str):
    """Export all signals to CSV matching the trade_journal.csv format."""
    conn = db._conn
    cursor = await conn.execute(
        "SELECT s.*, "
        "  (SELECT price FROM tp_hits WHERE signal_id = s.id AND tp_level = 1 AND price IS NOT NULL LIMIT 1) as tp1_price, "
        "  (SELECT price FROM tp_hits WHERE signal_id = s.id AND tp_level = 2 AND price IS NOT NULL LIMIT 1) as tp2_price, "
        "  (SELECT price FROM tp_hits WHERE signal_id = s.id AND tp_level = 3 AND price IS NOT NULL LIMIT 1) as tp3_price "
        "FROM signals s ORDER BY s.datetime"
    )
    rows = await cursor.fetchall()

    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow([
            'Date', 'Time_IST', 'Msg_ID', 'Instrument', 'Direction', 'Reentry',
            'Has_Chart', 'Outcome', 'Max_TP', 'TP1_Price', 'TP2_Price', 'TP3_Price',
            'Max_RR', 'Max_Pips',
        ])
        for r in rows:
            r = dict(r)
            dt = datetime.fromisoformat(r['datetime'])
            writer.writerow([
                dt.strftime('%Y-%m-%d'), dt.strftime('%H:%M'),
                r['msg_id'], r['instrument'], r['direction'],
                'Y' if r['is_reentry'] else 'N',
                'Y' if r['has_chart'] else 'N',
                r['status'], r['max_tp_reached'],
                r['tp1_price'] or '', r['tp2_price'] or '', r['tp3_price'] or '',
                r['max_rr'] if r['max_rr'] > 0 else '',
                r['max_pips'] if r['max_pips'] > 0 else '',
            ])
    return len(rows)


async def export_json(db: Database, path: str):
    """Export full trade journal as JSON."""
    stats = await db.get_stats()
    conn = db._conn

    cursor = await conn.execute("SELECT * FROM signals ORDER BY datetime")
    signals = [dict(r) for r in await cursor.fetchall()]

    cursor = await conn.execute("SELECT * FROM tp_hits ORDER BY datetime")
    tp_hits = [dict(r) for r in await cursor.fetchall()]

    cursor = await conn.execute("SELECT * FROM sl_hits ORDER BY datetime")
    sl_hits = [dict(r) for r in await cursor.fetchall()]

    export = {
        'metadata': {
            'channel': 'Signal Channel',
            'exported_at': datetime.now().isoformat(),
            **stats,
        },
        'signals': signals,
        'tp_hits': tp_hits,
        'sl_hits': sl_hits,
    }

    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(export, f, indent=2, ensure_ascii=False, default=str)
    return len(signals)
