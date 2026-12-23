"""Promotion exclusions for the XCSQTG source, stored per forwarding rule."""
import asyncio
import hashlib
import io
import logging
import re

from PIL import Image
from telethon import utils as telegram_utils
from telethon.tl.types import PhotoStrippedSize

logger = logging.getLogger(__name__)
SOURCE_CHAT_ID = '3164818355'
BLOCKED_IMAGE_FINGERPRINTS = {
    'c31da972a5cac4963d57497f929f6c3852e518f970fe4ca68bac9d72ab8778bb':
        '018003c007e05fc07ff67ff207f00ff80fc00f800fe43fce07fe01e001c00180',
    '7b57b4d00b9f177fb316eff4bb2584003cdd009e9e7c2bafaa633e903fb5bfe0':
        '00000000000001c201c001c47d867c86008008060d060fff6dff6ddf2fbf0fef',
}

# Also match the zero-width separators used inside the name and contact handle.
_GAP = r'[\s\u200b-\u200f\u2060\ufeff*_]*'
_CONTACT = rf'x{_GAP}c{_GAP}s{_GAP}q{_GAP}(?:[·•.．]{_GAP})?m{_GAP}e(?![a-z0-9_-])'
_INVITE = rf'(?:https?://)?discord\.gg/{_CONTACT}/?(?:\?[^\s，。)]+)?'
PROMOTION = re.compile(
    rf'(?i)[*_]{{0,2}}(?:认准{_GAP}星{_GAP}辰{_GAP}社{_GAP}[群区]{_GAP}正品一手消息'
    rf'(?:[，,]?{_GAP}避免上当受骗)?|\[[^\]\n]*\]\({_INVITE}\)|{_INVITE}'
    rf'|(?:TG|Telegram){_GAP}[/／]{_GAP}微信{_GAP}联系[：:]?{_GAP}@?{_CONTACT}'
    rf'|(?<![a-z0-9_])@?{_CONTACT})[ \t*_，,。！!]*')


def rule_is_xcsqtg(rule):
    source = getattr(rule, 'source_chat', None)
    return str(getattr(source, 'telegram_chat_id', '')) == SOURCE_CHAT_ID


def clean_promotion(text):
    cleaned, count = PROMOTION.subn('', text or '')
    if not count:
        return text or ''
    return re.sub(r'\n(?:[ \t]*\n)+', '\n\n', cleaned).strip()


def image_is_blocked(data, fingerprints):
    if hashlib.sha256(data).hexdigest() in fingerprints:
        return True
    with Image.open(io.BytesIO(data)) as image:
        image.draft('L', (256, 256))
        pixels = image.convert('L').resize((16, 16), Image.Resampling.LANCZOS).tobytes()
    mean = sum(pixels) / len(pixels)
    digest = 0
    for value in pixels:
        digest = (digest << 1) | (value >= mean)
    # Telegram's inline previews are only about 40 pixels across.
    return any((digest ^ int(reference, 16)).bit_count() <= 32 for reference in fingerprints.values())


async def blocked_photo(message, fingerprints):
    media = getattr(message, 'media', None)
    photo = getattr(media, 'photo', None)
    document = getattr(media, 'document', None)
    if not photo and not (getattr(document, 'mime_type', '') or '').startswith('image/'):
        return False
    sizes = getattr(photo, 'sizes', None) or getattr(document, 'thumbs', None) or []
    inline = next((s for s in sizes if isinstance(s, PhotoStrippedSize)), None)
    try:
        if inline:
            data = telegram_utils.stripped_photo_to_jpg(inline.bytes)
        else:
            thumbs = [s for s in sizes if getattr(s, 'w', 0) >= 90]
            thumb = min(thumbs, key=lambda s: s.w, default=None)
            if not thumb and getattr(document, 'size', 0) > 10 * 1024 * 1024:
                return False
            data = await message.download_media(file=bytes, thumb=thumb)
        return bool(data) and await asyncio.to_thread(image_is_blocked, data, fingerprints)
    except Exception as exc:
        logger.warning('消息 %s 图片指纹检查失败 (%s)', message.id, type(exc).__name__)
        return False


async def filter_album(rule, messages):
    """Retain useful captions even if the corresponding picture was excluded."""
    fingerprints = {item.sha256: item.average_hash for item in rule.blocked_media}
    # A new binding can receive messages before the next startup migration.
    if not fingerprints:
        fingerprints = BLOCKED_IMAGE_FINGERPRINTS
    kept = []
    caption = ''
    for item in messages:
        caption = caption or clean_promotion(item.text)
        if await blocked_photo(item, fingerprints):
            logger.info('规则 %s 排除推广图片，消息 ID=%s', rule.id, item.id)
        else:
            kept.append(item)
    return kept, caption
