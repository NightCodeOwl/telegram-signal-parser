"""Rich console dashboard — live signal monitor."""
from datetime import datetime
from rich.console import Console
from rich.layout import Layout
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.live import Live

from db.database import Database

console = Console()


class Dashboard:
    def __init__(self, db: Database):
        self.db = db
        self._live: Live | None = None
        self._latest_signal: dict | None = None
        self._flash_text: str | None = None

    def make_layout(self, stats: dict, open_signals: list, recent: list, today: list) -> Layout:
        layout = Layout()
        layout.split_column(
            Layout(name="header", size=3),
            Layout(name="body"),
            Layout(name="footer", size=3),
        )
        layout["body"].split_row(
            Layout(name="left", ratio=2),
            Layout(name="right", ratio=1),
        )
        layout["left"].split_column(
            Layout(name="open_positions", ratio=1),
            Layout(name="recent", ratio=2),
        )

        # Header
        layout["header"].update(Panel(
            Text("Signal Channel — Live Signal Monitor", style="bold cyan", justify="center"),
            style="bold white on dark_blue",
        ))

        # Stats panel
        wr = stats.get('win_rate', 0)
        wr_style = 'bold green' if wr >= 80 else ('yellow' if wr >= 60 else 'red')
        stats_text = (
            f"[bold]Win Rate:[/]  [{wr_style}]{wr}%[/]\n"
            f"[bold]Total:[/]     {stats.get('total', 0)}\n"
            f"[bold]W/PW/L:[/]   {stats.get('wins', 0)}/{stats.get('partial_wins', 0)}/{stats.get('losses', 0)}\n"
            f"[bold]Open:[/]      {stats.get('open', 0)}\n"
            f"[bold]Avg RR:[/]    1:{stats.get('avg_rr', 0)}\n"
            f"[bold]Today:[/]     {len(today)} signals"
        )
        layout["right"].update(Panel(stats_text, title="Performance", border_style="green"))

        # Open positions
        open_table = Table(show_header=True, header_style="bold magenta", expand=True)
        open_table.add_column("Pair", style="cyan", width=10)
        open_table.add_column("Dir", width=6)
        open_table.add_column("Time", width=8)
        open_table.add_column("TP", width=4)
        open_table.add_column("RR", width=8)
        open_table.add_column("Status", width=8)

        for sig in open_signals[:8]:
            dt = datetime.fromisoformat(sig['datetime'])
            dir_style = 'green' if sig['direction'] == 'LONG' else 'red'
            open_table.add_row(
                sig['instrument'],
                f"[{dir_style}]{sig['direction']}[/]",
                dt.strftime('%H:%M'),
                str(sig['max_tp_reached']),
                f"1:{sig['max_rr']:.0f}" if sig['max_rr'] > 0 else '--',
                f"[bold green]{sig['status']}[/]" if sig['status'] == 'OPEN' else sig['status'],
            )

        if not open_signals:
            open_table.add_row("--", "--", "--", "--", "--", "[dim]No open trades[/]")

        layout["open_positions"].update(Panel(open_table, title="Open Positions", border_style="cyan"))

        # Recent activity
        recent_table = Table(show_header=True, header_style="bold yellow", expand=True)
        recent_table.add_column("Time", width=8)
        recent_table.add_column("Type", width=8)
        recent_table.add_column("Message", ratio=1)

        for msg in recent[:12]:
            dt = datetime.fromisoformat(msg['datetime'])
            ctype = msg.get('classified', '')
            type_style = {
                'entry': 'bold green', 'tp': 'bold cyan',
                'sl': 'bold red', 'management': 'yellow',
            }.get(ctype, 'dim')
            text_preview = (msg.get('text', '') or '')[:80]
            recent_table.add_row(
                dt.strftime('%H:%M'),
                f"[{type_style}]{(ctype or '?').upper()}[/]",
                text_preview,
            )

        layout["recent"].update(Panel(recent_table, title="Recent Activity", border_style="yellow"))

        # Footer
        flash = self._flash_text or ''
        now = datetime.now().strftime('%H:%M:%S IST')
        layout["footer"].update(Panel(
            f"[dim]{now}[/]  {flash}  [dim]Press Ctrl+C to stop[/]",
            style="dim",
        ))

        return layout

    async def render(self) -> Layout:
        stats = await self.db.get_stats()
        open_sigs = await self.db.get_all_open_signals()
        recent = await self.db.get_recent_activity(15)
        today = await self.db.get_today_signals()
        return self.make_layout(stats, open_sigs, recent, today)

    def flash(self, text: str):
        self._flash_text = text

    def clear_flash(self):
        self._flash_text = None
