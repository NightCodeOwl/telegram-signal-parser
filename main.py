#!/usr/bin/env python3
"""
Real-Time Telegram Signal Parser

Usage:
  python main.py                  # Start live signal monitor
  python main.py --backfill       # Import historical HTML exports
  python main.py --export         # Export trade journal to CSV/JSON
  python main.py --stats          # Show performance stats
"""
import sys
import os
import asyncio

# Add project root to path
sys.path.insert(0, os.path.dirname(__file__))


def load_config() -> dict:
    """Load config.toml."""
    config_path = os.path.join(os.path.dirname(__file__), 'config.toml')
    if sys.version_info >= (3, 11):
        import tomllib
        with open(config_path, 'rb') as f:
            return tomllib.load(f)
    else:
        import tomli
        with open(config_path, 'rb') as f:
            return tomli.load(f)


async def cmd_backfill(config: dict):
    """Import historical HTML exports into the database."""
    from db.database import Database
    from backfill.html_import import run

    db = await Database.create('trade_journal.db')
    try:
        html_path = config.get('backfill', {}).get(
            'html_export_path',
            'path/to/ChatExport',
        )
        await run(db, html_path)
    finally:
        await db.close()


async def cmd_export(config: dict):
    """Export trade journal to CSV and JSON."""
    from rich.console import Console
    from db.database import Database
    from journal.exporter import export_csv, export_json

    console = Console()
    db = await Database.create('trade_journal.db')
    try:
        export_dir = config.get('export', {}).get('export_dir', 'exports/')
        os.makedirs(export_dir, exist_ok=True)

        n = await export_csv(db, os.path.join(export_dir, 'trade_journal.csv'))
        console.print(f'[green]Exported {n} trades to {export_dir}/trade_journal.csv[/]')

        n = await export_json(db, os.path.join(export_dir, 'trade_journal.json'))
        console.print(f'[green]Exported {n} trades to {export_dir}/trade_journal.json[/]')
    finally:
        await db.close()


async def cmd_stats():
    """Show performance stats from the database."""
    from rich.console import Console
    from rich.table import Table
    from db.database import Database

    console = Console()
    db = await Database.create('trade_journal.db')
    try:
        stats = await db.get_stats()
        console.print()
        console.print('[bold cyan]Performance Stats[/]')
        console.print()

        table = Table(show_header=False, border_style='cyan')
        table.add_column('Metric', style='bold')
        table.add_column('Value', justify='right')
        table.add_row('Total Trades', str(stats['total']))
        table.add_row('Wins', str(stats['wins']))
        table.add_row('Partial Wins', str(stats['partial_wins']))
        table.add_row('Losses', str(stats['losses']))
        table.add_row('Open', str(stats['open']))
        table.add_row('Win Rate', f"{stats['win_rate']}%")
        table.add_row('Avg RR', f"1:{stats['avg_rr']}")
        console.print(table)
    finally:
        await db.close()


async def cmd_live(config: dict, code: str | None = None):
    """Start live signal monitoring."""
    from rich.console import Console
    from rich.live import Live

    from db.database import Database
    from telegram.client import create_client, start_client, resolve_channel
    from telegram.listener import register_listener
    from journal.trade_linker import TradeLinker
    from ui.dashboard import Dashboard
    from ui.alerts import AlertManager

    console = Console()
    console.print('[bold cyan]Starting Signal Monitor...[/]\n')

    # Initialize database
    db = await Database.create('trade_journal.db')

    # Initialize Telegram client (with 2FA support)
    client = create_client(config)
    await start_client(client, code=code)

    me = await client.get_me()
    console.print(f'[green]Logged in as {me.first_name} ({me.phone})[/]')

    # Resolve channel
    channel_name = config.get('telegram', {}).get('channel_name', 'Signal Channel')
    channel = await resolve_channel(client, channel_name)
    console.print(f'[green]Monitoring channel: {channel_name}[/]\n')

    # Initialize components
    linker = TradeLinker(db)
    dashboard = Dashboard(db)
    alerts = AlertManager(config)

    # Register listener
    from parser.llm_fallback import ClaudeFallback
    fallback = ClaudeFallback.from_config(config)
    if fallback:
        console.print(f'[green]Claude fallback enabled ({fallback.model}, '
                      f'min confidence {fallback.min_confidence})[/]')
    register_listener(client, channel, db, linker, dashboard, alerts, config, fallback=fallback)

    # Run with live dashboard
    async def refresh_dashboard(live: Live):
        while True:
            try:
                layout = await dashboard.render()
                live.update(layout)
            except Exception:
                pass
            await asyncio.sleep(1)

    with Live(console=console, refresh_per_second=1) as live:
        refresh_task = asyncio.create_task(refresh_dashboard(live))
        try:
            await client.run_until_disconnected()
        except KeyboardInterrupt:
            console.print('\n[yellow]Shutting down...[/]')
        finally:
            refresh_task.cancel()
            await db.close()
            await client.disconnect()


def main():
    config = load_config()

    if '--backfill' in sys.argv:
        asyncio.run(cmd_backfill(config))
    elif '--export' in sys.argv:
        asyncio.run(cmd_export(config))
    elif '--stats' in sys.argv:
        asyncio.run(cmd_stats())
    elif '--help' in sys.argv or '-h' in sys.argv:
        print(__doc__)
    else:
        # Extract --code value if provided (e.g., --code 11390)
        code = None
        if '--code' in sys.argv:
            idx = sys.argv.index('--code')
            if idx + 1 < len(sys.argv):
                code = sys.argv[idx + 1]
        asyncio.run(cmd_live(config, code=code))


if __name__ == '__main__':
    main()
