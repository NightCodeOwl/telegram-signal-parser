"""Desktop notifications and sound alerts for Windows."""
import threading


def _beep(freq: int, duration_ms: int):
    """Non-blocking beep using winsound in a thread."""
    def _do():
        try:
            import winsound
            winsound.Beep(freq, duration_ms)
        except Exception:
            pass
    threading.Thread(target=_do, daemon=True).start()


def _toast(title: str, message: str):
    """Non-blocking Windows toast notification."""
    def _do():
        try:
            from plyer import notification
            notification.notify(
                title=title,
                message=message,
                app_name='GOT Signal Parser',
                timeout=5,
            )
        except Exception:
            pass
    threading.Thread(target=_do, daemon=True).start()


class AlertManager:
    def __init__(self, config: dict):
        alerts = config.get('alerts', {})
        self.sound = alerts.get('sound_enabled', True)
        self.toast = alerts.get('toast_enabled', True)
        self.entry_freq = alerts.get('entry_beep_freq', 1000)
        self.entry_ms = alerts.get('entry_beep_ms', 500)
        self.tp_freq = alerts.get('tp_beep_freq', 1500)
        self.tp_ms = alerts.get('tp_beep_ms', 300)
        self.sl_freq = alerts.get('sl_beep_freq', 500)
        self.sl_ms = alerts.get('sl_beep_ms', 800)

    def notify_entry(self, instrument: str, direction: str):
        if self.sound:
            _beep(self.entry_freq, self.entry_ms)
        if self.toast:
            _toast(
                f'NEW SIGNAL: {instrument} {direction}',
                f'{instrument} {direction} — Entry Market Price\nCheck Telegram for chart!',
            )

    def notify_tp(self, instrument: str, tp_level: int, rr: float | None = None):
        if self.sound:
            _beep(self.tp_freq, self.tp_ms)
        if self.toast:
            rr_str = f' (RR 1:{rr:.0f})' if rr else ''
            _toast(
                f'TP{tp_level} HIT: {instrument}{rr_str}',
                f'{instrument} TP{tp_level} touched{rr_str}',
            )

    def notify_sl(self, instrument: str | None):
        if self.sound:
            _beep(self.sl_freq, self.sl_ms)
        if self.toast:
            _toast(
                f'SL HIT: {instrument or "Unknown"}',
                'Stop loss triggered — check Telegram',
            )
