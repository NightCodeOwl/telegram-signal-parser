"""Real-time trade linker — matches TP/SL events to open signals."""
from datetime import datetime
from db.database import Database
from parser.message_classifier import TPHitEvent, SLHitEvent, ManagementEvent


class TradeLinker:
    def __init__(self, db: Database):
        self.db = db

    async def link_tp(self, event: TPHitEvent, msg_id: int, dt: datetime) -> int | None:
        """Link a TP hit to the matching open signal. Returns signal_id or None."""
        signal = await self._find_signal(event.instrument)
        if not signal:
            return None

        signal_id = signal['id']

        for hit in event.hits:
            await self.db.insert_tp_hit(
                msg_id=msg_id, dt=dt, signal_id=signal_id,
                instrument=event.instrument, tp_level=hit.tp_level,
                price=hit.price, rr=hit.rr, pips=hit.pips,
            )

        # Update signal stats
        max_tp = max(h.tp_level for h in event.hits)
        max_rr = max((h.rr for h in event.hits if h.rr), default=0)
        max_pips = max((h.pips for h in event.hits if h.pips), default=0)

        updates = {'status': 'WIN'}
        if max_tp == 99:
            max_tp = 7
        if max_tp > signal['max_tp_reached']:
            updates['max_tp_reached'] = max_tp
        if max_rr > signal['max_rr']:
            updates['max_rr'] = max_rr
        if max_pips > signal['max_pips']:
            updates['max_pips'] = max_pips

        await self.db.update_signal(signal_id, **updates)
        return signal_id

    async def link_sl(self, event: SLHitEvent, msg_id: int, dt: datetime) -> int | None:
        """Link an SL hit to the matching open signal. Returns signal_id or None."""
        signal = await self._find_signal(event.instrument)
        if not signal:
            return None

        signal_id = signal['id']
        await self.db.insert_sl_hit(
            msg_id=msg_id, dt=dt, signal_id=signal_id,
            instrument=event.instrument,
        )

        # If signal already had TPs, it's a partial win; otherwise a loss
        if signal['max_tp_reached'] > 0:
            status = 'PARTIAL_WIN'
        else:
            status = 'LOSS'

        await self.db.update_signal(signal_id, status=status, closed_at=dt.isoformat())
        return signal_id

    async def link_management(self, event: ManagementEvent, msg_id: int, dt: datetime) -> int | None:
        """Link a management event to the matching open signal."""
        signal = await self._find_signal(event.instrument)
        if not signal:
            return None

        signal_id = signal['id']
        await self.db.insert_management(
            msg_id=msg_id, dt=dt, signal_id=signal_id,
            instrument=event.instrument, action=event.action,
        )

        # If CLOSE_ALL, mark signal as closed
        if event.action == 'CLOSE_ALL':
            status = 'WIN' if signal['max_tp_reached'] > 0 else 'UNKNOWN'
            await self.db.update_signal(signal_id, status=status, closed_at=dt.isoformat())

        return signal_id

    async def _find_signal(self, instrument: str | None) -> dict | None:
        """Find the best matching open signal for an instrument."""
        if instrument:
            signal = await self.db.get_open_signal(instrument)
            if signal:
                return signal
        # Fallback: most recently opened signal (any instrument)
        return await self.db.get_any_open_signal()
