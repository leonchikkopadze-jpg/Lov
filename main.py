import os
import re
import json
import asyncio

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession

# ============ НАСТРОЙКИ (Railway Variables) ============
api_id = int(os.environ['API_ID'])
api_hash = os.environ['API_HASH']
session = os.environ['SESSION']

BOT_USERNAME = 'PashaGiftsBot'
CHANNEL_USERNAME = 'PaulGifting'

PROCESSED_FILE = '/data/processed.json'  # Volume с путём /data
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

    async def send_safe(target, text, retries=5):
        for _ in range(retries):
            try:
                return await client.send_message(target, text)
            except FloodWaitError as e:
                print(f'⏸️ FloodWait {e.seconds}s')
                await asyncio.sleep(e.seconds + 1)
        raise RuntimeError('FloodWait не прошёл')

    async def process_gift(start_code, msg_id):
        print(f'\n🔄 Код: {start_code}')
        pending[msg_id] = start_code
        await send_safe(BOT_USERNAME, f'/start {start_code}')
        print(f'✅ Отправил /start {start_code}')

        for _ in range(300):
            await asyncio.sleep(1)
            if msg_id not in pending:
                return True

        print('❌ Время вышло')
        pending.pop(msg_id, None)
        return False

    @client.on(events.NewMessage(chats=CHANNEL_USERNAME))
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
                print(f'⏭️ Уже обработано: {start_code}')
                return

            processed.add(start_code)
            save_processed(processed)
            print(f'🎁 Новый подарок: {start_code}')

            await asyncio.sleep(0.2)
            asyncio.create_task(process_gift(start_code, message.id))
            return

        # 2) Сообщение без кнопок — пароль
        if message.text:
            for mid in list(pending):
                if message.id > mid:
                    match = re.search(r'[Пп]ароль:\s*(.+)', message.text)
                    password = match.group(1) if match else message.text
                    password = clean_password(password)

                    await send_safe(BOT_USERNAME, password)
                    print(f'✅ Отправлено: "{password}"')

                    pending.pop(mid, None)
                    break

    await client.connect()
    if not await client.is_user_authorized():
        raise SystemExit('❌ SESSION недействительна, создайте новую через gen.py')

    await client.get_entity(CHANNEL_USERNAME)
    print(f'🚀 Запущено, слушаю @{CHANNEL_USERNAME}')
    await client.run_until_disconnected()


if __name__ == '__main__':
    asyncio.run(main())
