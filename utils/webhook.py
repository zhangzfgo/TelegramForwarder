"""Lightweight JSON delivery: media metadata only, never attachments."""
import asyncio
import logging

import aiohttp

from filters.context import MessageContext
from filters.delay_filter import DelayFilter
from filters.keyword_filter import KeywordFilter
from filters.replace_filter import ReplaceFilter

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
    if not await KeywordFilter().process(context):
        return False
    await ReplaceFilter().process(context)

    media = []
    for message in messages:
        placeholder = media_placeholder(message)
        if placeholder:
            media.append({'message_id': message.id, 'type': placeholder})
    text = '\n'.join(part for part in [context.message_text, *(item['type'] for item in media)] if part)
    if not text:
        return False
    payload = {
        'rule_id': rule.id,
        'chat_id': str(event.chat_id),
        'message_id': event.message.id,
        'grouped_id': str(context.media_group_id) if context.media_group_id is not None else None,
        'text': text,
        'media': media,
    }
    timeout = aiohttp.ClientTimeout(total=rule.webhook_timeout)
    token = getattr(rule, 'webhook_token', '') or ''
    headers = {'Authorization': f'Bearer {token}'} if token else {}
    async with aiohttp.ClientSession(timeout=timeout) as session:
        # Do not follow redirects or include the destination URL in error logs.
        async with session.post(rule.webhook_url, json=payload, headers=headers, allow_redirects=False) as response:
            if not 200 <= response.status < 300:
                logger.warning('规则 %s Webhook 返回 HTTP %s', rule.id, response.status)
                raise RuntimeError(f'Webhook HTTP {response.status}')
    logger.info('规则 %s Webhook 推送成功', rule.id)
    return True
