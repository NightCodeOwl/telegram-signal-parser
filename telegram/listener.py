"""Real-time Telegram message listener and signal dispatcher."""
from datetime import datetime, timezone, timedelta
from telethon import TelegramClient, events

from parser.message_classifier import (
    classify, EntrySignal, TPHitEvent, SLHitEvent, ManagementEvent,
)
from db.database import Database
from journal.trade_linker import TradeLinker
from ui.dashboard import Dashboard
from ui.alerts import AlertManager

IST = timedelta(hours=5, minutes=30)


def register_listener(
    client: TelegramClient,
    channel,
    db: Database,
    linker: TradeLinker,
    dashboard: Dashboard,
    alerts: AlertManager,
    config: dict,
    fallback=None,
):
    """Register the NewMessage event handler on the client.

    `fallback` is an optional parser.llm_fallback.ClaudeFallback used only for
    messages the regex classifier can't place.
    """

    filters_cfg = config.get('filters', {})
    allowed_instruments = filters_cfg.get('instruments', [])
    skip_reentries = filters_cfg.get('skip_reentries', False)
    skip_risk_taker = filters_cfg.get('skip_risk_taker', False)

    @client.on(events.NewMessage(chats=[channel]))
    async def on_new_message(event):
        text = event.message.text or ''
        msg_id = event.message.id
        has_photo = bool(event.message.photo)

        # Convert to IST
        utc_dt = event.message.date.replace(tzinfo=None)
        dt = utc_dt + IST

        # Classify
        result = classify(text, timestamp=dt, has_photo=has_photo)
        llm_audit = None
        if result is None and fallback is not None:
            fb = await fallback.classify(text, timestamp=dt, has_photo=has_photo)
            result, llm_audit = fb.event, fb.audit

        # Determine classification label
        if isinstance(result, EntrySignal):
            classified = 'entry'
        elif isinstance(result, TPHitEvent):
            classified = 'tp'
        elif isinstance(result, SLHitEvent):
            classified = 'sl'
        elif isinstance(result, ManagementEvent):
            classified = 'management'
        else:
            classified = None

        # Store raw message
        await db.insert_raw_message(msg_id, dt, text, has_photo, classified)
        if llm_audit is not None:
            await db.insert_llm_classification(msg_id, llm_audit)
            if llm_audit['accepted']:
                dashboard.flash(
                    f'[magenta]Claude parsed:[/] {llm_audit["label"]} '
                    f'({llm_audit["confidence"]:.0%})'
                )

        if result is None:
            return

        # ── Entry Signal ─────────────────────────────────────
        if isinstance(result, EntrySignal):
            # Apply filters
            if allowed_instruments and result.instrument not in allowed_instruments:
                return
            if skip_reentries and result.is_reentry:
                return
            if skip_risk_taker and 'RISK TAKER' in text.upper():
                return

            signal_id = await db.insert_signal(
                msg_id=msg_id, dt=dt,
                instrument=result.instrument,
                direction=result.direction,
                is_reentry=result.is_reentry,
                has_chart=result.has_chart,
            )

            alerts.notify_entry(result.instrument, result.direction)
            dashboard.flash(
                f'[bold green]NEW SIGNAL:[/] {result.instrument} {result.direction}'
                f'{" (re-entry)" if result.is_reentry else ""}'
            )

        # ── TP Hit ───────────────────────────────────────────
        elif isinstance(result, TPHitEvent):
            signal_id = await linker.link_tp(result, msg_id, dt)
            if result.hits:
                best = max(result.hits, key=lambda h: h.tp_level)
                alerts.notify_tp(
                    result.instrument or '??',
                    best.tp_level,
                    rr=best.rr,
                )
                rr_str = f' RR 1:{best.rr:.0f}' if best.rr else ''
                dashboard.flash(
                    f'[bold cyan]TP{best.tp_level} HIT:[/] {result.instrument or "??"}{rr_str}'
                )

        # ── SL Hit ───────────────────────────────────────────
        elif isinstance(result, SLHitEvent):
            signal_id = await linker.link_sl(result, msg_id, dt)
            alerts.notify_sl(result.instrument)
            dashboard.flash(f'[bold red]SL HIT:[/] {result.instrument or "??"}')

        # ── Management ───────────────────────────────────────
        elif isinstance(result, ManagementEvent):
            signal_id = await linker.link_management(result, msg_id, dt)
            action_display = result.action.replace('_', ' ').title()
            dashboard.flash(f'[yellow]{action_display}:[/] {result.instrument or "??"}')
