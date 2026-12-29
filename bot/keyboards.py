from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Скачать по ссылке", callback_data="download")],
        [InlineKeyboardButton(text="Где взять ссылку?", callback_data="help")],
    ])


def after_download(label="Скачать ещё"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data="download")]
    ])
