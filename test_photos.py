import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from io import BytesIO
from PIL import Image

from bot.downloader import InstagramPostIE, download_media, download_one


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        data = self.path.encode()
        if self.path.endswith(".jpg"):
            stream = BytesIO()
            Image.new("RGB", (20 if self.path == "/large.jpg" else 10, 10)).save(stream, "WEBP")
            data = stream.getvalue()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class Photos(unittest.TestCase):
    @patch("bot.downloader.download_file", side_effect=[None, "alt.jpg"])
    def test_distinct_cdn_only(self, fetch):
        item = {"id":"4", "format_id":"photo", "url":"https://one.fbcdn.net/large.jpg",
                "thumbnails":[{"url":"https://one.fbcdn.net/small.jpg"},
                              {"url":"https://two.fbcdn.net.bad.org/x"},
                              {"url":"https://two.cdninstagram.com/alt.jpg"}]}
        self.assertEqual(download_one(None, item), "alt.jpg")
        self.assertEqual(fetch.call_args.args[1]["url"], "https://two.cdninstagram.com/alt.jpg")

    def test_photos_and_video_order(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        host = "http://127.0.0.1:%d/" % server.server_port
        photo = dict(pk="1212345678901", media_type=1, image_versions2={"candidates": [
            {"url":host+"large.jpg","width":1080}, {"url":host+"small.jpg","width":160}]})
        video = dict(pk="1212345678902", media_type=2,
                     video_versions=[{"url":host+"clip.mp4","width":720}])
        cases = [
            (photo, [b"/large.jpg"]),
            (video, [b"/clip.mp4"]),
            (dict(carousel_media=[photo, video, dict(photo,pk="1212345678903")]),
             [b"/large.jpg",b"/clip.mp4",b"/large.jpg"]),
        ]
        for product, contents in cases:
            def metadata(ie, url):
                return ie._extract_product(product, video_id="Test", get_comments=False)

            with TemporaryDirectory() as directory, patch.object(
                    InstagramPostIE, "_real_initialize", return_value=None), patch.object(
                    InstagramPostIE, "_real_extract", metadata):
                paths = download_media("https://www.instagram.com/p/Test/", directory)
                self.assertEqual(len(paths), len(contents))
                for path, expected in zip(paths, contents):
                    if expected.endswith(b".jpg"):
                        with Image.open(path) as image:
                            self.assertEqual((image.format, image.width), ("JPEG", 20))
                    else:
                        self.assertEqual(Path(path).read_bytes(), expected)
                self.assertEqual([Path(p).suffix for p in paths],
                                 [Path(x.decode()).suffix for x in contents])

    def test_no_video_cover(self):
        item = InstagramPostIE()._extract_product_media(dict(
            media_type=2, image_versions2={"candidates":[{"url":"https://example.org/cover.jpg"}]}))
        self.assertEqual(item["formats"], [])
