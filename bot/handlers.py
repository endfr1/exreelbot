import asyncio
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, InputMediaPhoto, InputMediaVideo, Message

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
CAPTION = "Скачано в @exreelbot"
VIDEO = (".mp4", ".webm", ".mov", ".mkv")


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


def batches(slides):
    """Telegram accepts 2–10 items. Keep 11 together as 9 + 2."""
    while slides:
        size = 9 if len(slides) == 11 else 10
        yield slides[:size]
        slides = slides[size:]


async def deliver(message: Message, slides):
    """Return the original slide numbers delivered without retrying uncertain sends."""
    if not slides:
        return []
    try:
        if len(slides) == 1:
            _, path = slides[0]
            if path.startswith("https://"):
                await message.answer_photo(path, caption=CAPTION)
            elif path.lower().endswith(VIDEO):
                await message.answer_video(FSInputFile(path), caption=CAPTION)
            else:
                try:
                    await message.answer_photo(FSInputFile(path), caption=CAPTION)
                except TelegramBadRequest:
                    await message.answer_document(FSInputFile(path), caption=CAPTION)
        else:
            media = []
            for _, path in slides:
                remote = path.startswith("https://")
                kind = InputMediaVideo if not remote and path.lower().endswith(VIDEO) else InputMediaPhoto
                media.append(kind(media=path if remote else FSInputFile(path),
                                  caption=None if media else CAPTION))
            await message.answer_media_group(media=media)
    except TelegramBadRequest as error:
        if len(slides) == 1:
            return []
        # Rebuild only on explicit rejection. Never resend an album after a timeout.
        failed = re.search(r"failed to send message #([1-9]\d*)", error.message, re.I)
        if failed and int(failed.group(1)) <= len(slides):
            index = int(failed.group(1)) - 1
            return await deliver(message, slides[:index] + slides[index+1:])
        local = [slide for slide in slides if not slide[1].startswith("https://")]
        if local and len(local) < len(slides):
            return await deliver(message, local)
        return []
    except (TelegramAPIError, OSError):
        return []
    return [number for number, _ in slides]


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
    sent = set()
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
        slides = [(number, path) for number, path in enumerate(files, 1) if path]
        for group in batches(slides):
            sent.update(await deliver(message, group))
        if len(sent) != len(files):
            missing = ", ".join(str(n) for n in range(1, len(files) + 1) if n not in sent)
            await update(status, f"Отправлено {len(sent)} из {len(files)}. "
                         f"Не удалось отправить позиции {missing}. "
                         "Попробуй повторить позже.", main_menu())
            return
    await update(status, f"Готово. Файлов в чате: {len(sent)}.", after_download())
