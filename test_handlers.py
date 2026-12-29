import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from aiogram.types import Message

from bot import handlers


class BotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.chat = Mock(spec=Message)
        self.chat.text = "https://www.instagram.com/reel/AbC_123-/?igsh=abc"
        self.chat.answer = AsyncMock()
        self.chat.answer_photo = AsyncMock()
        self.chat.answer_video = AsyncMock()
        self.chat.answer_media_group = AsyncMock()

    def test_links(self):
        self.assertEqual(handlers.media_url(self.chat.text),
                         "https://www.instagram.com/reel/AbC_123-/")
        for bad in ("https://instagram.com.evil.org/p/a", "https://instagram.com@evil.org/p/a",
                    "https://www.instagram.com/user/", "https://instagram.com/p/aaa/../link",
                    "https://instagram.com/p/aaa/?q=a b", "https://[", "instagram.com"):
            self.assertIsNone(handlers.media_url(bad))

    async def test_menu(self):
        await handlers.start(self.chat)
        markup = self.chat.answer.await_args.kwargs["reply_markup"]
        self.assertEqual([row[0].callback_data for row in markup.inline_keyboard],
                         ["download", "help"])
        for data, expected in (("download", handlers.PROMPT), ("help", handlers.HELP)):
            callback = Mock(data=data, message=self.chat, answer=AsyncMock())
            await handlers.menu(callback)
            callback.answer.assert_awaited_once()
            self.assertEqual(self.chat.answer.await_args.args[0], expected)

    @patch("bot.handlers.download_media")
    async def test_non_text(self, download):
        self.chat.text = None
        await handlers.handle(self.chat)
        download.assert_not_called()
        self.chat.answer.assert_awaited_once()

    @patch("bot.handlers.download_media", return_value=["video.mp4", "photo.jpg"])
    async def test_album(self, download):
        await handlers.handle(self.chat)
        self.chat.answer_media_group.assert_awaited_once()
        group = self.chat.answer_media_group.await_args.kwargs["media"]
        self.assertEqual([v.type for v in group], ["video", "photo"])
        self.assertEqual([v.caption for v in group], ["Скачано в @exreelbot", None])
        self.chat.answer_video.assert_not_called()
        self.chat.answer_photo.assert_not_called()
        self.assertIn("2", self.chat.answer.return_value.edit_text.await_args.args[0])
        self.assertFalse(Path(download.call_args.args[1]).exists())

    @patch("bot.handlers.download_media", return_value=["large.jpg"])
    async def test_photo_fallback(self, _):
        self.chat.answer_photo.side_effect = handlers.TelegramBadRequest(
            method=Mock(), message="PHOTO_INVALID_DIMENSIONS")
        self.chat.answer_document = AsyncMock()
        await handlers.handle(self.chat)
        self.chat.answer_document.assert_awaited_once()
        self.assertEqual(self.chat.answer_document.await_args.kwargs["caption"], handlers.CAPTION)
        self.assertIn("1", self.chat.answer.return_value.edit_text.await_args.args[0])

    @patch("bot.handlers.download_media", side_effect=RuntimeError("private detail"))
    async def test_error(self, _):
        await handlers.handle(self.chat)
        result = self.chat.answer.return_value.edit_text.await_args.args[0]
        self.assertIn("Не удалось", result)
        self.assertNotIn("private detail", result)

    @patch("bot.handlers.download_media", return_value=["a.jpg", None])
    async def test_partial_upload(self, _):
        await handlers.handle(self.chat)
        self.assertEqual(self.chat.answer_photo.await_args.kwargs["caption"], handlers.CAPTION)
        self.assertIn("1 из 2", self.chat.answer.return_value.edit_text.await_args.args[0])

    @patch("bot.handlers.download_media", return_value=[
        "1.jpg", "2.jpg", "3.jpg", "https://images.fbcdn.net/test.jpg", "5.jpg"])
    async def test_failed_fourth_slide(self, _):
        self.chat.answer_media_group.side_effect = [
            handlers.TelegramBadRequest(method=Mock(), message="Wrong type of the web page content"), None]
        await handlers.handle(self.chat)
        self.assertEqual(self.chat.answer_media_group.await_count, 2)
        group = self.chat.answer_media_group.await_args.kwargs["media"]
        self.assertEqual([x.media.filename for x in group], ["1.jpg", "2.jpg", "3.jpg", "5.jpg"])
        self.assertIn("позиции 4", self.chat.answer.return_value.edit_text.await_args.args[0])
        self.assertIn("4 из 5", self.chat.answer.return_value.edit_text.await_args.args[0])

    async def test_group_boundaries(self):
        for count, expected in [(2,[2]),(10,[10]),(11,[9,2]),(20,[10,10])]:
            self.assertEqual([len(x) for x in handlers.batches(list(range(count)))], expected)

    async def test_no_duplicate_after_timeout(self):
        self.chat.answer_media_group.side_effect = TimeoutError()
        self.assertEqual(await handlers.deliver(self.chat, [(1,"a.jpg"),(2,"b.jpg")]), [])
        self.chat.answer_media_group.assert_awaited_once()

    async def test_single_video(self):
        self.assertEqual(await handlers.deliver(self.chat, [(1,"a.mp4")]), [1])
        self.assertEqual(self.chat.answer_video.await_args.kwargs["caption"], handlers.CAPTION)

    async def test_bad_index(self):
        self.chat.answer_media_group.side_effect = [
            handlers.TelegramBadRequest(method=Mock(), message="Failed to send message #2"), None]
        self.assertEqual(await handlers.deliver(self.chat, [(1,"a.jpg"),(2,"b.jpg"),(3,"c.jpg")]), [1,3])
