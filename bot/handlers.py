import asyncio
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, Message

from bot.downloader import download_media
from bot.keyboards import after_download, main_menu

router = Router()
slots = asyncio.Semaphore(2)

INTRO = (
    "<b>Фото и видео из Instagram</b>\n\n"
    "Пришли ссылку на Reel или публикацию из открытого профиля. "
    "Я отправлю видео или фото в этот чат."
)
HELP = (
    "<b>Как скопировать ссылку</b>\n\n"
    "1. Открой ролик или публикацию в Instagram.\n"
    "2. Нажми «Поделиться» → «Копировать ссылку».\n"
    "3. Вставь ссылку сюда отдельным сообщением.\n\n"
    "Закрытые профили и истории не поддерживаются. "
    "Сохраняй только материалы, на которые у тебя есть права."
)
PROMPT = "Пришли одну ссылку на Reel или публикацию в Instagram."


def media_url(text: str) -> str | None:
    """Accept direct post links only. Discard tracking parameters."""
    try:
        url = urlsplit(text.strip())
    except ValueError:
        return None
    if url.scheme not in {"http", "https"} or url.netloc.lower() not in {
        "instagram.com", "www.instagram.com", "m.instagram.com"
    }:
        return None
    if any(char.isspace() for char in text.strip()):
        return None
    match = re.fullmatch(
        r"/(?:[\w.]+/)?(reels?|p|tv)/([a-zA-Z0-9_-]+)/?", url.path
    )
    if not match:
        return None
    kind, code = match.groups()
    if kind == "reels":
        kind = "reel"
    return f"https://www.instagram.com/{kind}/{code}/"


@router.message(CommandStart())
async def start(message: Message):
    await message.answer(INTRO, reply_markup=main_menu())


@router.message(Command("help"))
async def help_message(message: Message):
    await message.answer(HELP, reply_markup=after_download("Скачать по ссылке"))


@router.callback_query(F.data.in_({"download", "help"}))
async def menu(query: CallbackQuery):
    await query.answer()
    if isinstance(query.message, Message):
        if query.data == "help":
            await help_message(query.message)
        else:
            await query.message.answer(PROMPT)


async def update(status: Message, text: str, keyboard):
    try:
        await status.edit_text(text, reply_markup=keyboard)
    except TelegramAPIError:
        # The user may have removed the progress message.
        await status.answer(text, reply_markup=keyboard)


@router.message()
async def handle(message: Message):
    if not message.text:
        await message.answer("Мне нужна ссылка в виде текста. " + PROMPT, reply_markup=main_menu())
        return

    url = media_url(message.text)
    if not url:
        await message.answer(
            "Не вижу прямой ссылки на публикацию. " + PROMPT,
            reply_markup=main_menu(),
        )
        return

    status = await message.answer("Загружаю публикацию из Instagram…")
    sent = 0
    with TemporaryDirectory(prefix="exreel-") as directory:
        try:
            async with slots:
                files = await asyncio.to_thread(download_media, url, directory)
        except Exception:
            # Extractors raise different exceptions. Do not expose raw URLs or traces.
            files = []
        if not files:
            await update(
                status,
                "Не удалось получить файлы из Instagram. Ссылку я распознал. "
                "Возможно, публикация требует входа или Instagram временно ограничил загрузку.",
                main_menu(),
            )
            return
        for path in files:
            if not path:
                continue
            try:
                if path.startswith("https://"):
                    await message.answer_photo(path)
                elif path.lower().endswith((".mp4", ".webm", ".mov", ".mkv")):
                    await message.answer_video(FSInputFile(path))
                else:
                    try:
                        await message.answer_photo(FSInputFile(path))
                    except TelegramBadRequest:
                        await message.answer_document(FSInputFile(path))
                sent += 1
            except (TelegramAPIError, OSError):
                continue
        if sent != len(files):
            await update(status, f"Отправлено файлов: {sent} из {len(files)}. "
                         "Часть файлов недоступна или превышает лимит Telegram. "
                         "Попробуй повторить позже.", main_menu())
            return
    await update(status, f"Готово. Файлов в чате: {sent}.", after_download())
