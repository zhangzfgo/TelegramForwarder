"""Exercise actual Telegram send arguments without contacting Telegram."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from telethon import Button

from enums.enums import ForwardMode, MessageMode, PreviewMode
from filters.context import MessageContext
from filters.replace_filter import ReplaceFilter
from filters.reply_filter import ReplyFilter
from filters.sender_filter import SenderFilter
from utils.rule_editor import PreviewDraft
from utils.rule_preview import run_preview
from utils.text_replacements import apply_replacements


class LinkButtonDeliveryTests(unittest.IsolatedAsyncioTestCase):
    def context(self, topic=0, enabled=True):
        rule = NS(id=7, use_bot=True, enable_link_button=enabled,
                  link_button_url='example.com/about', link_button_text='打开官网',
                  target_chat=NS(telegram_chat_id='-100999', name='目标'), target_topic_id=topic,
                  enable_only_push=False, enable_push=False, enable_comment_button=False,
                  message_mode=MessageMode.HTML, is_preview=PreviewMode.OFF)
        client = NS(get_entity=AsyncMock(), send_message=AsyncMock(),
                    send_file=AsyncMock(return_value=[NS(id=101), NS(id=102)]))
        event = NS(chat_id=-100555, message=NS(text='正文', grouped_id=None, media=None,
                                             buttons=[[Button.url('原按钮', 'https://example.org')]]))
        return MessageContext(client, event, 555, rule)

    async def test_text_appends_button_and_keeps_existing_buttons_and_topic(self):
        context = self.context(topic=12)
        self.assertTrue(await SenderFilter()._process(context))
        call = context.client.send_message.await_args
        self.assertEqual(call.args, (-100999, '正文'))
        self.assertEqual(call.kwargs['reply_to'], 12)
        rows = call.kwargs['buttons']
        self.assertEqual([row[0].text for row in rows], ['原按钮', '打开官网'])
        self.assertEqual(rows[1][0].url, 'https://example.com/about')
        # Appending must not mutate the original source message's keyboard.
        self.assertEqual(len(context.event.message.buttons), 1)

    async def test_single_media_and_oversize_text_have_button(self):
        with tempfile.TemporaryDirectory() as directory:
            context = self.context()
            media = Path(directory) / 'image.jpg'
            media.write_bytes(b'image')
            context.media_files = [str(media)]
            self.assertTrue(await SenderFilter()._process(context))
            call = context.client.send_file.await_args
            self.assertEqual(call.kwargs['caption'], '正文')
            self.assertEqual(call.kwargs['buttons'][-1][0].text, '打开官网')
            context = self.context()
            context.skipped_media = [(NS(), 99, 'large.mp4')]
            context.event.message.id = 11
            self.assertTrue(await SenderFilter()._process(context))
            call = context.client.send_message.await_args
            self.assertIn('超过大小限制', call.args[1])
            self.assertEqual(call.kwargs['buttons'][-1][0].text, '打开官网')

    async def test_album_replies_once_in_same_topic_and_combines_comment_button(self):
        for topic in (0, 1, 12):
            for comments in (False, True):
                with self.subTest(topic=topic, comments=comments), tempfile.TemporaryDirectory() as directory:
                    context = self.context(topic)
                    media = Path(directory) / 'image.jpg'
                    media.write_bytes(b'image')
                    context.is_media_group = True
                    context.rule.enable_comment_button = comments
                    context.comment_link = 'https://t.me/example/5?comment=1' if comments else None
                    context.media_group_messages = [NS(media=True, download_media=AsyncMock(return_value=str(media)))]
                    self.assertTrue(await SenderFilter()._process(context))
                    album = context.client.send_file.await_args
                    self.assertNotIn('buttons', album.kwargs)
                    self.assertEqual(album.kwargs['reply_to'], 12 if topic == 12 else None)
                    self.assertTrue(await ReplyFilter()._process(context))
                    context.client.send_message.assert_awaited_once()
                    reply = context.client.send_message.await_args.kwargs
                    self.assertEqual(reply['reply_to'], 101)
                    self.assertEqual(reply['buttons'][-1][0].text, '打开官网')
                    self.assertEqual(len(reply['buttons']), 2 if comments else 1)
                    if topic:
                        self.assertEqual(reply['entity'].channel_id, 999)

    async def test_disabled_button_preserves_existing_keyboard_and_skips_album_reply(self):
        context = self.context(enabled=False)
        self.assertTrue(await SenderFilter()._process(context))
        self.assertEqual(context.client.send_message.await_args.kwargs['buttons'], context.event.message.buttons)
        context.is_media_group = True
        context.forwarded_messages = [NS(id=101)]
        context.client.send_message.reset_mock()
        self.assertTrue(await ReplyFilter()._process(context))
        context.client.send_message.assert_not_awaited()

    async def test_no_album_reply_without_forwarded_messages_or_in_push_only_mode(self):
        context = self.context()
        context.is_media_group = True
        self.assertTrue(await ReplyFilter()._process(context))
        context.forwarded_messages = [NS(id=101)]
        context.rule.enable_only_push = True
        self.assertTrue(await ReplyFilter()._process(context))
        context.client.send_message.assert_not_awaited()

    async def test_reply_failure_is_reported(self):
        context = self.context()
        context.is_media_group = True
        context.forwarded_messages = [NS(id=101)]
        context.client.send_message.side_effect = RuntimeError('send failed')
        self.assertFalse(await ReplyFilter()._process(context))
        self.assertTrue(context.errors)

    async def test_preview_and_live_replacements_skip_footer_without_affecting_webhook(self):
        draft = PreviewDraft(enable_rule=True, use_bot=True, forward_mode='blacklist', is_replace=True,
                             enable_reverse_blacklist=False, enable_reverse_whitelist=False,
                             enable_link_button=True, link_button_url='example.com',
                             replacements=[{'pattern': '广告', 'content': ''},
                                           {'pattern': r'\s{0}\Z', 'content': r'\n\n官网：example.com'}],
                             message='正文广告')
        preview = await asyncio.to_thread(run_preview, draft.model_dump(mode='json'), False)
        context = NS(rule=draft.as_rule(), message_text=draft.message, errors=[])
        context.rule.id = 7
        self.assertTrue(await ReplaceFilter()._process(context))
        self.assertEqual(context.message_text, '正文')
        self.assertEqual(preview['text'], context.message_text)
        self.assertEqual(preview['link_buttons'], [{'text': '🔗 访问官网', 'url': 'https://example.com'}])
        # Webhook uses shared replacements with its default arguments.
        self.assertEqual(apply_replacements(draft.message, draft.as_rule())[0], '正文\n\n官网：example.com')
        draft.is_replace = False
        preview = await asyncio.to_thread(run_preview, draft.model_dump(mode='json'), False)
        self.assertEqual(preview['text'], '正文广告')
        self.assertEqual(len(preview['link_buttons']), 1)
        draft.use_bot = False
        preview = await asyncio.to_thread(run_preview, draft.model_dump(mode='json'), False)
        self.assertEqual(preview['link_buttons'], [])
        draft.use_bot = True
        draft.forward_mode = ForwardMode.WHITELIST
        preview = await asyncio.to_thread(run_preview, draft.model_dump(mode='json'), False)
        self.assertEqual(preview['link_buttons'], [])


if __name__ == '__main__':
    unittest.main()
