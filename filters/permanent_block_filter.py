from copy import copy

from filters.base_filter import BaseFilter
from utils.permanent_blocklist import filter_album, rule_is_xcsqtg
from utils.media import collect_messages


class PermanentBlockFilter(BaseFilter):
    """Filter the same album snapshot that the media pipeline will send."""

    async def _process(self, context):
        if not rule_is_xcsqtg(context.rule):
            return True
        event = context.event
        messages = await collect_messages(event)
        kept, caption = await filter_album(context.rule, messages)
        if not kept:
            if not caption:
                return False
            # Isolate the sanitized message from other rules and the Webhook branch.
            event.message = copy(event.message)
            event.message.media = None
            context.is_media_group = False
        elif context.is_media_group:
            context.filtered_album = kept
        elif not caption and (not event.message.media or hasattr(event.message.media, 'webpage')):
            return False
        context.message_text = context.check_message_text = caption
        return True
