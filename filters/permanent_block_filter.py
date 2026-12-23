import logging

from filters.base_filter import BaseFilter
from utils.permanent_blocklist import messages_are_blocked

logger = logging.getLogger(__name__)


class PermanentBlockFilter(BaseFilter):
    """Reject the configured promotional text or images for XCSQTG rules."""

    async def _process(self, context):
        message = context.event.message
        messages = [message]
        if getattr(message, 'grouped_id', None):
            try:
                async for item in context.client.iter_messages(
                        context.event.chat_id, limit=20,
                        min_id=message.id - 10, max_id=message.id + 10):
                    if item.grouped_id == message.grouped_id:
                        messages.append(item)
            except Exception:
                logger.warning('读取媒体组进行推广内容检查失败', exc_info=True)
        hashes = {item.average_hash for item in getattr(context.rule, 'blocked_media', [])}
        if await messages_are_blocked(context.rule, messages, hashes or None):
            context.should_forward = False
            logger.info('规则 %s 命中 XCSQTG 永久排除项', context.rule.id)
            return False
        return True
