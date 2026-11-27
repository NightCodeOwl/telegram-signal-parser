"""Async SQLite database layer for the trade journal."""
import os
import aiosqlite
from datetime import datetime

SCHEMA_PATH = os.path.join(os.path.dirname(__file__), 'schema.sql')


class Database:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    @classmethod
    async def create(cls, db_path: str) -> 'Database':
        db = cls(db_path)
        db._conn = await aiosqlite.connect(db_path)
        db._conn.row_factory = aiosqlite.Row
        with open(SCHEMA_PATH) as f:
            await db._conn.executescript(f.read())
        await db._conn.commit()
        return db

    async def close(self):
        if self._conn:
            await self._conn.close()

    # ── Raw messages ─────────────────────────────────────────────

    async def insert_raw_message(self, msg_id: int, dt: datetime, text: str,
                                  has_photo: bool = False, classified: str | None = None):
        await self._conn.execute(
            'INSERT OR IGNORE INTO raw_messages (msg_id, datetime, text, has_photo, classified) '
            'VALUES (?, ?, ?, ?, ?)',
            (msg_id, dt.isoformat(), text, int(has_photo), classified),
        )
        await self._conn.commit()

    async def insert_llm_classification(self, msg_id: int, audit: dict):
        await self._conn.execute(
            'INSERT INTO llm_classifications (msg_id, created_at, model, label, confidence, '
            'accepted, reason, error, raw_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (msg_id, datetime.now().isoformat(), audit.get('model'), audit.get('label'),
             audit.get('confidence'), int(bool(audit.get('accepted'))), audit.get('reason'),
             audit.get('error'), audit.get('raw')),
        )
        await self._conn.commit()

    async def get_unclassified_messages(self, limit: int = 1000) -> list[dict]:
        cur = await self._conn.execute(
            'SELECT msg_id, datetime, text, has_photo FROM raw_messages '
            'WHERE classified IS NULL AND text IS NOT NULL AND TRIM(text) != "" '
            'ORDER BY msg_id DESC LIMIT ?', (limit,))
        return [dict(r) for r in await cur.fetchall()]

    # ── Signals ──────────────────────────────────────────────────

    async def insert_signal(self, msg_id: int, dt: datetime, instrument: str,
                             direction: str, is_reentry: bool = False,
                             has_chart: bool = False) -> int:
        cursor = await self._conn.execute(
            'INSERT INTO signals (msg_id, datetime, instrument, direction, is_reentry, has_chart) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            (msg_id, dt.isoformat(), instrument, direction, int(is_reentry), int(has_chart)),
        )
        await self._conn.commit()
        return cursor.lastrowid

    async def get_open_signal(self, instrument: str) -> dict | None:
        """Get the most recent OPEN signal for an instrument."""
        cursor = await self._conn.execute(
            "SELECT * FROM signals WHERE instrument = ? AND status = 'OPEN' "
            "ORDER BY datetime DESC LIMIT 1",
            (instrument,),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_any_open_signal(self) -> dict | None:
        """Get the most recently opened signal (any instrument)."""
        cursor = await self._conn.execute(
            "SELECT * FROM signals WHERE status = 'OPEN' ORDER BY datetime DESC LIMIT 1",
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_all_open_signals(self) -> list[dict]:
        cursor = await self._conn.execute(
            "SELECT * FROM signals WHERE status = 'OPEN' ORDER BY datetime DESC",
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def update_signal(self, signal_id: int, **kwargs):
        sets = ', '.join(f'{k} = ?' for k in kwargs)
        vals = list(kwargs.values()) + [signal_id]
        await self._conn.execute(f'UPDATE signals SET {sets} WHERE id = ?', vals)
        await self._conn.commit()

    # ── TP hits ──────────────────────────────────────────────────

    async def insert_tp_hit(self, msg_id: int, dt: datetime, signal_id: int | None,
                             instrument: str | None, tp_level: int,
                             price: float | None = None, rr: float | None = None,
                             pips: int | None = None) -> int:
        cursor = await self._conn.execute(
            'INSERT INTO tp_hits (msg_id, signal_id, datetime, instrument, tp_level, price, rr, pips) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (msg_id, signal_id, dt.isoformat(), instrument, tp_level, price, rr, pips),
        )
        await self._conn.commit()
        return cursor.lastrowid

    # ── SL hits ──────────────────────────────────────────────────

    async def insert_sl_hit(self, msg_id: int, dt: datetime, signal_id: int | None,
                             instrument: str | None) -> int:
        cursor = await self._conn.execute(
            'INSERT INTO sl_hits (msg_id, signal_id, datetime, instrument) VALUES (?, ?, ?, ?)',
            (msg_id, signal_id, dt.isoformat(), instrument),
        )
        await self._conn.commit()
        return cursor.lastrowid

    # ── Management events ────────────────────────────────────────

    async def insert_management(self, msg_id: int, dt: datetime, signal_id: int | None,
                                 instrument: str | None, action: str) -> int:
        cursor = await self._conn.execute(
            'INSERT INTO management_events (msg_id, signal_id, datetime, instrument, action) '
            'VALUES (?, ?, ?, ?, ?)',
            (msg_id, signal_id, dt.isoformat(), instrument, action),
        )
        await self._conn.commit()
        return cursor.lastrowid

    # ── Stats queries ────────────────────────────────────────────

    async def get_stats(self) -> dict:
        """Get aggregate performance stats."""
        total = await self._scalar("SELECT COUNT(*) FROM signals")
        wins = await self._scalar("SELECT COUNT(*) FROM signals WHERE status = 'WIN'")
        partial = await self._scalar("SELECT COUNT(*) FROM signals WHERE status = 'PARTIAL_WIN'")
        losses = await self._scalar("SELECT COUNT(*) FROM signals WHERE status = 'LOSS'")
        open_count = await self._scalar("SELECT COUNT(*) FROM signals WHERE status = 'OPEN'")
        avg_rr = await self._scalar("SELECT AVG(max_rr) FROM signals WHERE max_rr > 0")
        decided = wins + partial + losses
        win_rate = (wins + partial) / decided * 100 if decided > 0 else 0
        return {
            'total': total, 'wins': wins, 'partial_wins': partial,
            'losses': losses, 'open': open_count,
            'win_rate': round(win_rate, 1),
            'avg_rr': round(avg_rr or 0, 1),
        }

    async def get_today_signals(self) -> list[dict]:
        today = datetime.now().strftime('%Y-%m-%d')
        cursor = await self._conn.execute(
            "SELECT * FROM signals WHERE datetime LIKE ? ORDER BY datetime DESC",
            (f'{today}%',),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def get_recent_activity(self, limit: int = 15) -> list[dict]:
        cursor = await self._conn.execute(
            "SELECT msg_id, datetime, text, classified FROM raw_messages "
            "WHERE classified IS NOT NULL ORDER BY datetime DESC LIMIT ?",
            (limit,),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def _scalar(self, sql: str, params=()) -> int | float:
        cursor = await self._conn.execute(sql, params)
        row = await cursor.fetchone()
        return row[0] if row and row[0] is not None else 0
