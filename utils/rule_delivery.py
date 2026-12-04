"""Run independent delivery branches and wait for both without losing exceptions."""
import asyncio
import logging

from utils.webhook import copy_event, send_webhook

logger = logging.getLogger(__name__)


async def deliver_rule(client, event, chat_id, rule, telegram_forwarder):
    if not rule.enable_rule:
        return

    async def isolated(name, action):
        try:
            return await action()
        except Exception as exc:
            # Client exceptions may contain a secret URL. Log the type only.
            logger.error('规则 %s %s 投递失败 (%s)', rule.id, name, type(exc).__name__)
            return False

    branches = []
    telegram_event, webhook_event = copy_event(event), copy_event(event)
    if getattr(rule, 'enable_telegram', True):
        branches.append(isolated('Telegram', lambda: telegram_forwarder(client, telegram_event, chat_id, rule)))
    if getattr(rule, 'enable_webhook', False):
        branches.append(isolated('Webhook', lambda: send_webhook(client, webhook_event, chat_id, rule)))
    return await asyncio.gather(*branches)
