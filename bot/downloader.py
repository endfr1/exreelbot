import yt_dlp
from yt_dlp.extractor.instagram import InstagramIE
from urllib.parse import urlsplit
from pathlib import Path
from PIL import Image, ImageOps


class InstagramPostIE(InstagramIE):
    """Keep Instagram's video handling, including the original carousel order."""

    def _extract_product_media(self, product_media):
        item = super()._extract_product_media(product_media)
        # Video covers must never be sent in place of a failed video.
        kind = product_media.get('media_type')
        if item['formats'] or kind not in (1, '1', None) or product_media.get('is_video'):
            return item
        images = list(reversed(item.get('thumbnails') or []))
        if kind is None and product_media.get('is_video') is not False:
            return item
        if not images and (product_media.get('display_url') or '').startswith('https://'):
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
        'retries': 1,
        'playlistend': 20,
        'max_filesize': 49_000_000,
        'restrictfilenames': True,
        'noplaylist': False,
        'merge_output_format': 'mp4',
        'http_headers': {
            'User-Agent': 'Mozilla/5.0'
        }
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.add_info_extractor(InstagramPostIE())
        info = ydl.extract_info(url, download=False, ie_key=InstagramPostIE.ie_key())
        entries = list(info.get("entries", [info]))[:20]
        return [download_one(ydl, item) if item else None for item in entries]


def download_file(ydl, item, photo):
    try:
        ydl.process_info(item)
        path = Path(ydl.prepare_filename(item))
        if path.is_file() and 0 < path.stat().st_size <= 49_000_000:
            if photo:
                with Image.open(path) as image:
                    if image.format != "JPEG":
                        output = path.with_suffix(".telegram.jpg")
                        ImageOps.exif_transpose(image).convert("RGB").save(output, quality=94)
                        return str(output)
            return str(path)
    except (yt_dlp.utils.DownloadError, OSError, Image.DecompressionBombError):
        pass
    return None


def cdn_host(url):
    try:
        link = urlsplit(url)
        if (link.scheme == "https" and link.hostname
                and link.hostname.endswith((".fbcdn.net", ".cdninstagram.com"))
                and link.username is None and link.password is None and link.port in (None, 443)):
            return link.hostname
    except ValueError:
        pass
    return None


def download_one(ydl, item):
    # Instagram may provide several sizes on the same unreachable host.
    # Only try a different host if Instagram supplied its exact signed URL.
    photo = item.get("format_id") == "photo"
    remote = item.get("url", "")
    primary = cdn_host(remote)
    path = download_file(ydl, item, photo)
    if path or not photo:
        return path
    for candidate in item.get("thumbnails") or []:
        alt = candidate.get("url") or ""
        host = cdn_host(alt)
        if host and host != primary:
            # Avoid resuming a partial file at a different resolution.
            other = dict(item, id=f"{item['id']}_alt", url=alt)
            path = download_file(ydl, other, True)
            break
    return path or (remote if primary else None)
