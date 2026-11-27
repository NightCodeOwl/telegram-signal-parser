"""Telethon client setup and authentication (supports 2FA)."""
import os
from getpass import getpass
from telethon import TelegramClient
from dotenv import load_dotenv


def create_client(config: dict) -> TelegramClient:
    """Create and return a Telethon client (not yet started)."""
    load_dotenv()

    api_id = os.getenv('TELEGRAM_API_ID')
    api_hash = os.getenv('TELEGRAM_API_HASH')

    if not api_id or not api_hash:
        raise RuntimeError(
            'Missing TELEGRAM_API_ID or TELEGRAM_API_HASH in .env file.\n'
            'Get them from https://my.telegram.org/apps\n'
            'Copy .env.example to .env and fill in your credentials.'
        )

    session_file = config.get('telegram', {}).get('session_file', 'signal_parser.session')

    client = TelegramClient(session_file, int(api_id), api_hash)
    return client


async def start_client(client: TelegramClient, code: str | None = None):
    """Start the client with phone number, login code, and 2FA support.

    Telethon handles the SRP protocol internally — we just provide
    the password via a callable so it prompts only when 2FA is required.

    Auth values are resolved in order: function arg → env var → interactive prompt.
    """
    phone = lambda: os.getenv('TELEGRAM_PHONE', '') or input('Phone number: ')

    # Login code (OTP sent by Telegram)
    env_code = code or os.getenv('TELEGRAM_CODE')
    if env_code:
        _code_used = False
        def code_cb():
            nonlocal _code_used
            if not _code_used:
                _code_used = True
                return env_code
            return input('Code expired or invalid, enter new code: ')
    else:
        code_cb = lambda: input('Enter the code Telegram sent you: ')

    # 2FA password
    env_password = os.getenv('TELEGRAM_2FA_PASSWORD')
    password = (lambda: env_password) if env_password else (lambda: getpass('2FA Password: '))

    await client.start(phone=phone, code_callback=code_cb, password=password)


async def resolve_channel(client: TelegramClient, channel_name: str):
    """Resolve a channel name to a Telethon entity.

    Tries direct lookup first, then searches through user's dialogs
    for a partial name match (case-insensitive).
    """
    # Try direct lookup (works for usernames like @channel_name)
    try:
        entity = await client.get_entity(channel_name)
        return entity
    except Exception:
        pass

    # Search through dialogs for a name match
    search = channel_name.upper()
    async for dialog in client.iter_dialogs():
        if search in (dialog.name or '').upper():
            return dialog.entity

    raise RuntimeError(
        f'Could not find channel "{channel_name}". '
        f'Make sure you are a member of this channel.'
    )
