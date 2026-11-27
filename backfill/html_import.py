"""Import historical HTML exports into the SQLite database."""
import os
from html.parser import HTMLParser
from datetime import datetime

from db.database import Database
from parser.message_classifier import (
    classify, EntrySignal, TPHitEvent, SLHitEvent, ManagementEvent,
)
from journal.trade_linker import TradeLinker


class TelegramHTMLParser(HTMLParser):
    """Parse Telegram HTML export files into message dicts."""

    def __init__(self):
        super().__init__()
        self.messages: list[dict] = []
        self._msg: dict = {}
        self._in_message = False
        self._in_text = False
        self._in_from = False
        self._buf = ''

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        cl = ad.get('class', '')
        if 'message default' in cl:
            self._in_message = True
            self._msg = {
                'id': ad.get('id', ''), 'text': '', 'from': '',
                'date': '', 'photo': '', 'file': '',
            }
        if self._in_message:
            if 'from_name' in cl:
                self._in_from = True; self._buf = ''
            if cl == 'text':
                self._in_text = True; self._buf = ''
            if 'date details' in cl:
                self._msg['date'] = ad.get('title', '')
            if tag == 'br' and self._in_text:
                self._buf += '\n'
            if tag == 'a' and 'photo_wrap' in cl:
                self._msg['photo'] = ad.get('href', '')
            if tag == 'a' and 'media_file' in cl:
                self._msg['file'] = ad.get('href', '')

    def handle_data(self, data):
        if self._in_from:
            self._buf += data
        if self._in_text:
            self._buf += data

    def handle_endtag(self, tag):
        if self._in_from and tag == 'div':
            self._msg['from'] = self._buf.strip()
            self._in_from = False
        if self._in_text and tag == 'div':
            self._msg['text'] = self._buf.strip()
            self._in_text = False
            self.messages.append(dict(self._msg))
            self._in_message = False


def _parse_date(d: str) -> datetime | None:
    try:
        return datetime.strptime(d.split(' UTC')[0], '%d.%m.%Y %H:%M:%S')
    except (ValueError, IndexError):
        return None


def _msg_id_from_html(html_id: str) -> int:
    """Convert 'message1234' to integer 1234, or hash for safety."""
    num = ''.join(c for c in html_id if c.isdigit() or c == '-')
    try:
        return int(num)
    except ValueError:
        return abs(hash(html_id)) % (2**31)


async def run(db: Database, html_path: str):
    """Import all HTML message files from an export directory."""
    from rich.console import Console
    from rich.progress import Progress

    console = Console()
    linker = TradeLinker(db)

    # Find all HTML files
    html_files = sorted(
        f for f in os.listdir(html_path)
        if f.startswith('messages') and f.endswith('.html')
    )

    if not html_files:
        console.print(f'[red]No message HTML files found in {html_path}[/]')
        return

    # Parse all messages
    all_msgs = []
    console.print(f'[cyan]Parsing {len(html_files)} HTML files...[/]')
    for fname in html_files:
        parser = TelegramHTMLParser()
        with open(os.path.join(html_path, fname), 'r', encoding='utf-8') as f:
            parser.feed(f.read())
        for m in parser.messages:
            m['datetime'] = _parse_date(m['date'])
        all_msgs.extend(m for m in parser.messages if m['datetime'])

    all_msgs.sort(key=lambda x: x['datetime'])
    console.print(f'[green]Parsed {len(all_msgs)} messages[/]')

    # Import into DB
    entries = 0
    tps = 0
    sls = 0
    mgmt = 0

    with Progress() as progress:
        task = progress.add_task('Importing...', total=len(all_msgs))

        for m in all_msgs:
            msg_id = _msg_id_from_html(m['id'])
            dt = m['datetime']
            text = m['text']
            has_photo = bool(m['photo'])

            result = classify(text, timestamp=dt, has_photo=has_photo)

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

            await db.insert_raw_message(msg_id, dt, text, has_photo, classified)

            if isinstance(result, EntrySignal):
                await db.insert_signal(
                    msg_id=msg_id, dt=dt,
                    instrument=result.instrument,
                    direction=result.direction,
                    is_reentry=result.is_reentry,
                    has_chart=result.has_chart,
                )
                entries += 1

            elif isinstance(result, TPHitEvent):
                await linker.link_tp(result, msg_id, dt)
                tps += 1

            elif isinstance(result, SLHitEvent):
                await linker.link_sl(result, msg_id, dt)
                sls += 1

            elif isinstance(result, ManagementEvent):
                await linker.link_management(result, msg_id, dt)
                mgmt += 1

            progress.update(task, advance=1)

    console.print(f'\n[bold green]Import complete![/]')
    console.print(f'  Messages:   {len(all_msgs)}')
    console.print(f'  Entries:    {entries}')
    console.print(f'  TP hits:    {tps}')
    console.print(f'  SL hits:    {sls}')
    console.print(f'  Management: {mgmt}')

    stats = await db.get_stats()
    console.print(f'\n  Win Rate:   {stats["win_rate"]}%')
    console.print(f'  Avg RR:     1:{stats["avg_rr"]}')
