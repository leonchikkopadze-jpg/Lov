import os
import re
import json
import asyncio

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError, UserAlreadyParticipantError
from telethon.tl.functions.channels import JoinChannelRequest
from telethon.tl.functions.messages import ImportChatInviteRequest
from telethon.sessions import StringSession

# ============ НАСТРОЙКИ (Railway Variables) ============
api_id = int(os.environ['API_ID'])
api_hash = os.environ['API_HASH']
session = os.environ['SESSION']

BOT_USERNAME = 'PashaGiftsBot'
CHANNEL_USERNAME = 'PaulGifting'

PROCESSED_FILE = '/data/processed.json'  # Volume с путём /data

SPONSOR_EVERY = 300  # раз в 5 минут /start боту
POLL_EVERY = 1       # раз в 1 сек сами смотрим канал
MAX_JOINS = 5        # не больше подписок за один раз
# =======================================================


LAT_TO_CYR = {
    'a': 'а', 'e': 'е', 'o': 'о', 'p': 'р', 'c': 'с', 'x': 'х',
    'y': 'у', 'k': 'к', 'm': 'м', 't': 'т', 'b': 'в', 'h': 'н',
    'A': 'А', 'E': 'Е', 'O': 'О', 'P': 'Р', 'C': 'С', 'X': 'Х',
    'Y': 'У', 'K': 'К', 'M': 'М', 'T': 'Т', 'B': 'В', 'H': 'Н',
}


def normalize_ru(text):
    """Заменяет латинские двойники на кириллицу."""
    if not text:
        return text
    return ''.join(LAT_TO_CYR.get(ch, ch) for ch in text)


def lower_except_first(text):
    """Все буквы после первой делает маленькими. Первую не трогает."""
    for i, ch in enumerate(text):
        if ch.isalpha():
            return text[:i + 1] + text[i + 1:].lower()
    return text


def clean_password(text):
    """Убирает ** в любом месте и лишние пробелы/кавычки по краям."""
    if not text:
        return text
    text = text.replace('**', '')
    text = text.strip().strip('`').strip('"').strip("'")
    text = normalize_ru(text)
    return lower_except_first(text.strip())


def parse_link(url):
    """Возвращает ('invite', hash), ('public', username) или None."""
    m = re.match(r'(?:https?://)?t\.me/(?:\+|joinchat/)([\w-]+)/?$', url)
    if m:
        return 'invite', m.group(1)
    m = re.match(r'(?:https?://)?t\.me/([A-Za-z]\w{3,})/?$', url)
    if m and not m.group(1).lower().endswith('bot'):
        return 'public', m.group(1)
    return None


def load_processed():
    if os.path.exists(PROCESSED_FILE):
        try:
            with open(PROCESSED_FILE, encoding='utf-8') as f:
                return set(json.load(f))
        except Exception as e:
            print(f'⚠️ Не прочитал processed: {e}')
    return set()


def save_processed(s):
    try:
        with open(PROCESSED_FILE, 'w', encoding='utf-8') as f:
            json.dump(list(s), f)
    except Exception as e:
        print(f'⚠️ Не сохранил processed: {e}')


processed = load_processed()
pending = {}  # msg_id -> start_code


async def main():
    client = TelegramClient(StringSession(session), api_id, api_hash)

    bots = {}

    async def send_safe(target, text, retries=5):
        for _ in range(retries):
            try:
                return await client.send_message(bots.get(target, target), text)
            except FloodWaitError as e:
                print(f'⏸️ FloodWait {e.seconds}s')
                await asyncio.sleep(e.seconds + 1)
        raise RuntimeError('FloodWait не прошёл')

    async def expire(msg_id):
        await asyncio.sleep(300)
        if pending.pop(msg_id, None):
            print('❌ Время вышло')

    @client.on(events.NewMessage(chats=CHANNEL_USERNAME))
    @client.on(events.MessageEdited(chats=CHANNEL_USERNAME))
    async def channel_handler(event):
        message = event.message

        # 1) Сообщение с кнопкой — новый подарок
        if message.buttons:
            start_code = None
            for row in message.buttons:
                for btn in row:
                    url = getattr(btn, 'url', None)
                    if url:
                        match = re.search(r'start=([^\s&]+)', url)
                        if match:
                            start_code = match.group(1)
                            break
                if start_code:
                    break

            if not start_code:
                print('❌ Код не найден')
                return
            if start_code in processed:
                return

            processed.add(start_code)
            pending[message.id] = start_code
            asyncio.create_task(expire(message.id))
            await send_safe(BOT_USERNAME, f'/start {start_code}')
            save_processed(processed)
            print(f'🎁 Новый подарок: {start_code}')
            return

        # 2) Сообщение без кнопок — пароль
        match = re.search(r'[Пп]ароль:\**\s*(.+)', message.text or '')
        if match:
            for mid in list(pending):
                if message.id > mid:
                    password = clean_password(match.group(1))

                    pending.pop(mid, None)
                    await send_safe(BOT_USERNAME, password)
                    print(f'✅ Отправлено: "{password}"')
                    break

    async def join(kind, value):
        try:
            if kind == 'invite':
                await client(ImportChatInviteRequest(value))
            else:
                await client(JoinChannelRequest(value))
            print(f'➕ Подписался: {value}')
        except UserAlreadyParticipantError:
            pass
        except FloodWaitError as e:
            print(f'⏸️ FloodWait на подписку: {e.seconds}s')
            await asyncio.sleep(e.seconds + 1)
        except Exception as e:
            print(f'⚠️ Не подписался на {value}: {e}')

    async def check_sponsors():
        sent = await send_safe(BOT_USERNAME, '/start')
        await asyncio.sleep(5)
        replies = await client.get_messages(BOT_USERNAME, limit=5, min_id=sent.id)
        for msg in replies:
            buttons = [b for row in (msg.buttons or []) for b in row]
            links = [parse_link(b.url) for b in buttons if getattr(b, 'url', None)]
            links = [x for x in links if x]
            check = next((b for b in buttons if 'провер' in b.text.lower()), None)
            if not check:
                continue
            for kind, value in links[:MAX_JOINS]:
                await join(kind, value)
                await asyncio.sleep(10)
            await check.click()
            print('🔎 Нажал «Проверить подписку»')
            return
        print('👌 Спонсоров нет')

    async def sponsor_loop():
        while True:
            try:
                if not pending:
                    await check_sponsors()
            except Exception as e:
                print(f'⚠️ Спонсоры: {e}')
            await asyncio.sleep(SPONSOR_EVERY)

    async def poll_loop():
        last = await client.get_messages(CHANNEL_USERNAME, limit=1)
        start_id = last[0].id if last else 0
        while True:
            await asyncio.sleep(POLL_EVERY)
            try:
                msgs = await client.get_messages(CHANNEL_USERNAME, limit=5, min_id=start_id)
                for m in reversed(msgs):
                    await channel_handler(events.NewMessage.Event(m))
            except FloodWaitError as e:
                await asyncio.sleep(e.seconds + 1)
            except Exception as e:
                print(f'⚠️ Опрос канала: {e}')

    await client.connect()
    if not await client.is_user_authorized():
        raise SystemExit('❌ SESSION недействительна, создайте новую через gen.py')

    bots[BOT_USERNAME] = await client.get_input_entity(BOT_USERNAME)
    await client.get_entity(CHANNEL_USERNAME)
    print(f'🚀 Запущено, слушаю @{CHANNEL_USERNAME}')
    tasks = [asyncio.create_task(sponsor_loop()), asyncio.create_task(poll_loop())]
    await client.run_until_disconnected()


if __name__ == '__main__':
    asyncio.run(main())
