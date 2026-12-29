import yt_dlp
from yt_dlp.extractor.instagram import InstagramIE
import time
from pathlib import Path


class InstagramPostIE(InstagramIE):
    """Keep Instagram's video handling, including the original carousel order."""

    def _extract_product_media(self, product_media):
        item = super()._extract_product_media(product_media)
        # Video covers must never be sent in place of a failed video.
        kind = product_media.get('media_type')
        if item['formats'] or kind not in (1, '1', None) or product_media.get('is_video'):
            return item
        images = item.get('thumbnails') or []
        if kind is None and product_media.get('is_video') is not False:
            return item
        if not images and product_media.get('display_url', '').startswith('https://'):
            images = [{'url': product_media['display_url']}]
        if images:
            best = max(images, key=lambda x: x.get('width') or 0)
            item['formats'] = [{
                'url': best['url'], 'format_id': 'photo', 'ext': 'jpg',
                'http_headers': {'Referer': 'https://www.instagram.com/'},
            }]
        return item


def download_media(url, directory='.'):
    ydl_opts = {
        'format': 'best[ext=mp4]/best',
        'outtmpl': str(Path(directory) / 'video_%(id)s.%(ext)s'),
        'quiet': True,
        'noprogress': True,
        'socket_timeout': 20,
        'retries': 2,
        'playlistend': 20,
        'max_filesize': 49_000_000,
        'restrictfilenames': True,
        'noplaylist': False,
        'merge_output_format': 'mp4',
        'http_headers': {
            'User-Agent': 'Mozilla/5.0'
        }
    }

    last_error = None

    for _ in range(3):  # retry
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.add_info_extractor(InstagramPostIE())
                info = ydl.extract_info(url, download=True, ie_key=InstagramPostIE.ie_key())

                if 'entries' in info:
                    files = []
                    for e in info['entries']:
                        if e:
                            files.append(ydl.prepare_filename(e))
                    return existing(files)
                else:
                    return existing([ydl.prepare_filename(info)])

        except Exception as e:
            last_error = e
            time.sleep(2)

    raise last_error

def existing(files):
    ready = [f for f in files if Path(f).is_file() and 0 < Path(f).stat().st_size <= 49_000_000]
    if not ready or len(ready) != len(files):
        raise ValueError("Some media could not be downloaded within the size limit")
    return ready
