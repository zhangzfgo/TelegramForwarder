"""Lightweight JSON delivery: media metadata only, never attachments."""
import asyncio
import logging
from datetime import timezone

import aiohttp
from telethon import utils as telegram_utils
from telethon.tl.types import PeerChannel

from filters.context import MessageContext
from filters.delay_filter import DelayFilter
from filters.keyword_filter import KeywordFilter
from filters.replace_filter import ReplaceFilter
from utils.permanent_blocklist import messages_are_blocked

logger = logging.getLogger(__name__)


def copy_event(event):
    # copy.copy recurses through NewMessage.Event.__getattr__ before message is
    # initialized. Copy its state directly, retaining client/session references.
    result = type(event).__new__(type(event))
    result.__dict__.update(event.__dict__)
    return result


def media_placeholder(message):
    """Use Telethon's message properties (videos are document media internally)."""
    media = getattr(message, 'media', None)
    document = getattr(message, 'document', None) or getattr(media, 'document', None)
    mime = getattr(document, 'mime_type', '') or ''
    if (getattr(message, 'video', None) or getattr(message, 'video_note', None)
            or getattr(message, 'gif', None) or mime.startswith('video/')):
        return 'video'
    if getattr(message, 'photo', None) or getattr(media, 'photo', None) or mime.startswith('image/'):
        return 'image'
    if getattr(message, 'voice', None):
        return 'voice'
    if getattr(message, 'audio', None) or mime.startswith('audio/'):
        return 'audio'
    if document:
        return 'file'
    # Web page previews are text, not media attachments.
    if media and not hasattr(media, 'webpage'):
        return 'media'
    return None


async def collect_messages(event):
    message = event.message
    group_id = getattr(message, 'grouped_id', None)
    if group_id is None:
        return [message]
    messages = {message.id: message}
    try:
        # Match the existing album collection window without downloading files.
        async with asyncio.timeout(15):
            await asyncio.sleep(1)
            async for item in event.client.iter_messages(
                    event.chat_id, limit=20, min_id=message.id - 10, max_id=message.id + 10):
                if item.grouped_id == group_id:
                    messages[item.id] = item
    except Exception:
        # A partial album must not be reported as a complete delivery.
        raise RuntimeError('读取 Webhook 媒体组失败') from None
    return [messages[key] for key in sorted(messages)]


async def source_url(event, message):
    """Link the canonical album message, without requiring a public username."""
    peer = getattr(message, 'peer_id', None)
    if isinstance(peer, PeerChannel):
        channel_id = peer.channel_id
    else:
        entity_id, peer_type = telegram_utils.resolve_id(event.chat_id)
        if peer_type is not PeerChannel:
            return None
        channel_id = entity_id
    chat = getattr(event, 'chat', None)
    if chat is None and callable(getattr(event, 'get_chat', None)):
        try:
            chat = await event.get_chat()
        except Exception:
            pass  # Links are optional; delivery must not depend on entity lookup.
    username = getattr(chat, 'username', None)
    if username:
        return f'https://t.me/{username}/{message.id}'
    return f'https://t.me/c/{channel_id}/{message.id}'


def message_payload(rule, chat_id, messages, text, link=None):
    """Only fields accepted by the receiver; IDs do not depend on album trigger."""
    blogger_name = (getattr(rule, 'webhook_blogger_name', '') or '').strip()
    if not blogger_name:
        logger.warning('规则 %s 未填写 Webhook 博主名称，请在网页配置', rule.id)
        raise ValueError('请先填写 Webhook 博主名称')
    messages = sorted(messages, key=lambda item: item.id)
    first = messages[0]
    kinds = {media_placeholder(item) for item in messages} & {'image', 'video'}
    kind = 'mixed' if len(kinds) == 2 else next(iter(kinds), 'text')
    if kind == 'text' and not text:
        return None
    group_id = getattr(first, 'grouped_id', None)
    identity = f'group:{group_id}' if group_id is not None else f'message:{first.id}'
    payload = {
        'blogger_name': blogger_name,
        'message': text or '',
        'type': kind,
        'source': 'telegram',
        'event_id': f'rule:{rule.id}:chat:{chat_id}:{identity}',
    }
    date = getattr(first, 'date', None)
    if date is not None:
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        payload['created_at'] = int(date.timestamp())
    if link:
        payload['source_url'] = link
    return payload


async def post_webhook(url, token, timeout, payload):
    """Shared by live and test delivery; errors never include credentials or URL."""
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.post(url, json=payload, headers=headers, allow_redirects=False) as response:
                if not 200 <= response.status < 300:
                    logger.warning('Webhook 返回 HTTP %s', response.status)
                    raise RuntimeError(f'Webhook HTTP {response.status}')
                return response.status
    except asyncio.TimeoutError:
        raise RuntimeError('Webhook 请求超时') from None
    except aiohttp.ClientError:
        raise RuntimeError('Webhook 连接失败，请检查地址和网络') from None


async def send_webhook(client, event, chat_id, rule):
    """Apply text rules in a separate context; no Telegram sending or media I/O."""
    # DelayFilter replaces event.message. Keep that mutation local to this branch.
    event = copy_event(event)
    context = MessageContext(client, event, chat_id, rule)
    await DelayFilter().process(context)
    context.media_group_id = getattr(event.message, 'grouped_id', None)
    context.is_media_group = context.media_group_id is not None
    messages = await collect_messages(event)
    if context.is_media_group:
        caption = next((item.text for item in messages if item.text), '')
        context.message_text = caption
        context.original_message_text = caption
        context.check_message_text = caption
    if await messages_are_blocked(rule, messages):
        logger.info('规则 %s 命中 XCSQTG 永久排除项，跳过 Webhook', rule.id)
        return False
    if not await KeywordFilter().process(context):
        return False
    await ReplaceFilter().process(context)

    payload = message_payload(rule, event.chat_id, messages, context.message_text,
                              await source_url(event, messages[0]))
    if payload is None:
        return False
    await post_webhook(rule.webhook_url, getattr(rule, 'webhook_token', '') or '',
                       rule.webhook_timeout, payload)
    logger.info('规则 %s Webhook 推送成功', rule.id)
    return True
