"""Per-rule blocklist for the XCSQTG promotional posts."""
import hashlib
import io
import logging
import re
import unicodedata

from PIL import Image

logger = logging.getLogger(__name__)
BLOCKED_SOURCE_ALIASES = ("星辰", "xcsqtg", "b圈实时监控、资讯")
BLOCKED_SOURCE_CHAT_IDS = frozenset({"3164818355"})
BLOCKED_TEXT_TERMS = ("星辰社群", "xcsqme", "discord.gg/xcsqme")
BLOCKED_IMAGE_SHA256 = frozenset({
    "c31da972a5cac4963d57497f929f6c3852e518f970fe4ca68bac9d72ab8778bb",
    "7b57b4d00b9f177fb316eff4bb2584003cdd009e9e7c2bafaa633e903fb5bfe0",
})
BLOCKED_IMAGE_AVERAGE_HASHES = frozenset({
    "018003c007e05fc07ff67ff207f00ff80fc00f800fe43fce07fe01e001c00180",
    "00000000000001c201c001c47d867c86008008060d060fff6dff6ddf2fbf0fef",
})
BLOCKED_IMAGE_FINGERPRINTS = {
    "c31da972a5cac4963d57497f929f6c3852e518f970fe4ca68bac9d72ab8778bb":
        "018003c007e05fc07ff67ff207f00ff80fc00f800fe43fce07fe01e001c00180",
    "7b57b4d00b9f177fb316eff4bb2584003cdd009e9e7c2bafaa633e903fb5bfe0":
        "00000000000001c201c001c47d867c86008008060d060fff6dff6ddf2fbf0fef",
}


def _normalize(value):
    value = unicodedata.normalize("NFKC", value or "").lower()
    return re.sub(r"[\u200b-\u200f\u2060\ufeff\s\u00b7·]+", "", value)


def rule_is_xcsqtg(rule):
    source = getattr(rule, "source_chat", None)
    candidates = (getattr(source, "name", ""), getattr(source, "username", ""),
                  getattr(source, "telegram_chat_id", ""))
    if str(getattr(source, "telegram_chat_id", "")) in BLOCKED_SOURCE_CHAT_IDS:
        return True
    return any(any(alias in _normalize(candidate) for alias in BLOCKED_SOURCE_ALIASES)
               for candidate in candidates)


def text_is_blocked(text):
    normalized = _normalize(text)
    return any(_normalize(term) in normalized for term in BLOCKED_TEXT_TERMS)


def average_hash(data):
    with Image.open(io.BytesIO(data)) as image:
        image = image.convert("L").resize((16, 16), Image.Resampling.LANCZOS)
        pixels = list(image.getdata())
    average = sum(pixels) / len(pixels)
    return "".join("1" if pixel >= average else "0" for pixel in pixels)


def image_is_blocked(data, hashes=None):
    if not data:
        return False
    if hashlib.sha256(data).hexdigest() in BLOCKED_IMAGE_SHA256:
        return True
    try:
        digest = average_hash(data)
    except Exception:
        logger.debug("无法解析图片，跳过推广图片指纹检查", exc_info=True)
        return False
    known = set(hashes or BLOCKED_IMAGE_AVERAGE_HASHES)
    return any(sum(a != b for a, b in zip(digest, item)) <= 24 for item in known)


def media_is_image(message):
    media = getattr(message, "media", None)
    document = getattr(message, "document", None) or getattr(media, "document", None)
    mime = getattr(document, "mime_type", "") or ""
    return bool(getattr(message, "photo", None) or getattr(media, "photo", None)
                or mime.startswith("image/"))


async def download_media_bytes(message):
    buffer = io.BytesIO()
    await message.download_media(file=buffer)
    return buffer.getvalue()


async def message_is_blocked(rule, message, media_hashes=None):
    if not rule_is_xcsqtg(rule):
        return False
    if text_is_blocked(getattr(message, "text", "") or getattr(message, "caption", "")):
        return True
    if not media_is_image(message):
        return False
    try:
        return image_is_blocked(await download_media_bytes(message), media_hashes)
    except Exception:
        logger.warning("推广图片检查失败，消息继续按其他规则处理", exc_info=True)
        return False


async def messages_are_blocked(rule, messages, media_hashes=None):
    for message in messages:
        if await message_is_blocked(rule, message, media_hashes):
            return True
    return False
