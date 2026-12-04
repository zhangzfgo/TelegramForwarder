"""Real HTTP payloads, media placeholders and independent branch delivery."""
import asyncio
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from aiohttp import web
import aiohttp
from telethon import events
from telethon.tl import types

from enums.enums import ForwardMode
from utils.rule_delivery import deliver_rule
from utils.webhook import media_placeholder, message_payload, send_webhook


def message(message_id=101, text='', **changes):
    values = dict(id=message_id, text=text, grouped_id=None, media=None, document=None,
                  peer_id=types.PeerChannel(123),
                  download_media=AsyncMock(side_effect=AssertionError('Webhook must not download media')))
    values.update(changes)
    return NS(**values)


class WebhookTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.authorization = []
        self.status = 200

        async def receive(request):
            self.authorization.append(request.headers.get('Authorization'))
            payload = await request.json()
            allowed = {'blogger_name', 'message', 'type', 'source', 'event_id', 'created_at', 'source_url'}
            if set(payload) - allowed or not {'blogger_name', 'message', 'type', 'event_id'} <= payload.keys():
                return web.Response(status=422)
            if payload['type'] not in ('text', 'image', 'video', 'mixed') or not payload['blogger_name']:
                return web.Response(status=422)
            self.requests.append((request.content_type, payload))
            return web.Response(status=self.status)

        app = web.Application()
        app.router.add_post('/hook', receive)
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        self.addAsyncCleanup(self.runner.cleanup)
        site = web.TCPSite(self.runner, '127.0.0.1', 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.rule = NS(id=7, enable_rule=True, enable_telegram=True, enable_webhook=True,
                       webhook_url=f'http://127.0.0.1:{port}/hook', webhook_timeout=1,
                       webhook_blogger_name='行情观察',
                       enable_delay=False, delay_seconds=0,
                       forward_mode=ForwardMode.BLACKLIST, keywords=[],
                       enable_reverse_blacklist=False, enable_reverse_whitelist=False,
                       is_filter_user_info=False, is_replace=False, replace_rules=[])
        self.event = NS(message=message(text='正文'), chat_id=-100123, client=NS())

    async def send(self):
        return await send_webhook(NS(), self.event, '123', self.rule)

    async def test_text_and_real_telethon_image_video_have_no_binary_payload(self):
        self.assertTrue(await self.send())
        self.assertEqual(self.requests[-1], ('application/json', {
            'blogger_name': '行情观察', 'message': '正文', 'type': 'text', 'source': 'telegram',
            'event_id': 'rule:7:chat:-100123:message:101', 'source_url': 'https://t.me/c/123/101',
        }))
        photo = types.Message(id=102, peer_id=types.PeerChannel(123), message='', media=types.MessageMediaPhoto(
            photo=types.PhotoEmpty(id=42)))
        video = types.Message(id=103, peer_id=types.PeerChannel(123), message='视频标题', media=types.MessageMediaDocument(
            document=types.Document(id=43, access_hash=1, file_reference=b'secret-binary',
                                    date=None, mime_type='video/mp4', size=999999999, dc_id=1,
                                    attributes=[types.DocumentAttributeVideo(duration=8, w=1920, h=1080)])))
        for item, text, kind in ((photo, '', 'image'), (video, '视频标题', 'video')):
            item._finish_init(NS(_mb_entity_cache={}, _self_id=999, parse_mode=None), {}, None)
            self.event.message = item
            with patch.object(item, 'download_media', AsyncMock()) as download:
                self.assertTrue(await self.send())
                download.assert_not_awaited()
            payload = self.requests[-1][1]
            self.assertEqual(payload['message'], text)
            self.assertEqual(payload['type'], kind)
            self.assertLess(len(json.dumps(payload)), 400)

    async def test_other_media_and_web_previews(self):
        for changes, expected in (
            ({'document': NS(mime_type='image/png')}, 'image'),
            ({'document': NS(mime_type='video/webm')}, 'video'),
            ({'voice': True, 'document': NS(mime_type='audio/ogg')}, 'voice'),
            ({'audio': True, 'document': NS(mime_type='audio/mp3')}, 'audio'),
            ({'document': NS(mime_type='application/pdf')}, 'file'),
            ({'media': NS(webpage=NS())}, None),
        ):
            item = message()
            item.__dict__.update(changes)
            self.assertEqual(media_placeholder(item), expected)

    async def test_bearer_token_only_in_header_and_optional(self):
        self.rule.webhook_token = 'receiver-secret.abc_123'
        self.assertTrue(await self.send())
        self.assertEqual(self.authorization[-1], f'Bearer {self.rule.webhook_token}')
        self.assertNotIn(self.rule.webhook_token, json.dumps(self.requests[-1][1]))
        self.rule.webhook_token = ''
        self.assertTrue(await self.send())
        self.assertIsNone(self.authorization[-1])

    async def test_repeated_single_message_is_identical_and_ids_are_scoped(self):
        self.assertTrue(await self.send())
        self.assertTrue(await self.send())
        self.assertEqual(self.requests[0], self.requests[1])
        original = self.requests[0][1]['event_id']
        self.event.message.id += 1
        self.assertTrue(await self.send())
        self.assertNotEqual(self.requests[-1][1]['event_id'], original)
        self.event.message.id -= 1
        self.event.chat_id = -100456
        self.assertTrue(await self.send())
        self.assertNotEqual(self.requests[-1][1]['event_id'], original)
        self.event.chat_id = -100123
        self.rule.id = 8
        self.assertTrue(await self.send())
        self.assertNotEqual(self.requests[-1][1]['event_id'], original)

    async def test_connection_error_is_safe_for_web_test_response(self):
        with patch('utils.webhook.aiohttp.ClientSession.post',
                   side_effect=aiohttp.ClientConnectionError('https://secret.example/?token=private')):
            with self.assertRaisesRegex(RuntimeError, '^Webhook 连接失败，请检查地址和网络$'):
                await self.send()

    async def test_album_sorted_combined_once_and_uses_caption_replacements(self):
        first = message(101, photo=True)
        first.grouped_id = 999
        second = message(102, text='原文', video=True)
        second.grouped_id = 999
        unrelated = message(103, photo=True)

        async def history(*args, **kwargs):
            for item in (unrelated, second, first):
                yield item

        self.event.message = second
        self.event.client = NS(iter_messages=history)
        self.rule.is_replace = True
        self.rule.replace_rules = [NS(pattern='原文', content='替换后')]
        # This branch must ignore Telegram-only media restrictions and switches.
        self.rule.enable_media_type_filter = True
        self.rule.enable_media_size_filter = True
        self.rule.only_rss = True
        self.rule.enable_only_push = True
        self.assertTrue(await self.send())
        self.assertEqual(len(self.requests), 1)
        payload = self.requests[0][1]
        self.assertEqual(payload['message'], '替换后')
        self.assertEqual(payload['type'], 'mixed')
        self.assertEqual(payload['event_id'], 'rule:7:chat:-100123:group:999')
        self.assertEqual(payload['source_url'], 'https://t.me/c/123/101')
        self.event.message = first
        self.assertTrue(await self.send())
        self.assertEqual(self.requests[1][1], payload)
        first.download_media.assert_not_awaited()
        second.download_media.assert_not_awaited()
        self.assertEqual(second.text, '原文')
        self.assertEqual(first.text, '')

    async def test_keyword_rejection_and_empty_text_do_not_send(self):
        self.rule.keywords = [NS(keyword='正文', is_regex=False, is_blacklist=True)]
        self.assertFalse(await self.send())
        self.rule.keywords = []
        self.event.message.text = ''
        self.assertFalse(await self.send())
        self.assertEqual(self.requests, [])

    async def test_telegram_exception_or_false_return_does_not_block_webhook(self):
        for sender in (AsyncMock(side_effect=ValueError('TG error')), AsyncMock(return_value=False)):
            result = await deliver_rule(NS(), self.event, '123', self.rule, sender)
            self.assertEqual(result, [False, True])
            sender.assert_awaited_once()
        self.assertEqual(len(self.requests), 2)

    async def test_http_error_does_not_block_telegram(self):
        self.status = 500
        sender = AsyncMock(return_value=True)
        result = await deliver_rule(NS(), self.event, '123', self.rule, sender)
        self.assertEqual(result, [True, False])
        sender.assert_awaited_once()
        self.assertEqual(len(self.requests), 1)

    async def test_redirect_is_rejected(self):
        self.status = 302
        with self.assertRaisesRegex(RuntimeError, 'HTTP 302'):
            await self.send()
        self.assertEqual(len(self.requests), 1)

    async def test_delay_refresh_cannot_mutate_telegram_event(self):
        original = self.event.message

        async def refresh(context):
            context.event.message = message(text='最新正文', photo=True)
            context.message_text = '最新正文'
            return True

        with patch('utils.webhook.DelayFilter.process', side_effect=refresh):
            self.assertTrue(await self.send())
        self.assertIs(self.event.message, original)
        self.assertEqual(self.requests[-1][1]['message'], '最新正文')
        self.assertEqual(self.requests[-1][1]['type'], 'image')

    async def test_slow_webhook_does_not_delay_telegram_and_timeout_is_contained(self):
        entered, release, sent = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def receive(request):
            entered.set()
            await release.wait()
            return web.Response()

        app = web.Application()
        app.router.add_post('/hook', receive)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        self.rule.webhook_url = f'http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/hook'

        async def sender(*args):
            # Prove sending proceeds while the HTTP request is still pending.
            await entered.wait()
            sent.set()
            return True

        task = asyncio.create_task(deliver_rule(NS(), self.event, '123', self.rule, sender))
        try:
            await asyncio.wait_for(sent.wait(), timeout=0.8)
            self.assertFalse(task.done())
            self.assertEqual(await asyncio.wait_for(task, 2), [True, False])
        finally:
            release.set()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def test_independent_switches_and_disabled_rule(self):
        sender = AsyncMock()
        self.rule.enable_telegram = False
        self.assertEqual(await deliver_rule(NS(), self.event, '123', self.rule, sender), [True])
        sender.assert_not_awaited()
        self.rule.enable_telegram = True
        self.rule.enable_webhook = False
        await deliver_rule(NS(), self.event, '123', self.rule, sender)
        sender.assert_awaited_once()
        self.assertEqual(len(self.requests), 1)
        self.rule.enable_rule = False
        await deliver_rule(NS(), self.event, '123', self.rule, sender)
        sender.assert_awaited_once()

    async def test_branch_event_mutation_is_local(self):
        original = self.event.message

        async def sender(client, event, *args):
            event.message = message(text='TG changed')
            return True

        result = await deliver_rule(NS(), self.event, '123', self.rule, sender)
        self.assertEqual(result, [True, True])
        self.assertIs(self.event.message, original)
        self.assertEqual(self.requests[-1][1]['message'], '正文')

    async def test_real_telethon_event_is_preserved_across_branches(self):
        original = types.Message(id=101, peer_id=types.PeerChannel(123), message='正文')
        event = events.NewMessage.Event(original)
        event._set_client(NS(_mb_entity_cache={}, _self_id=999, parse_mode=None))

        async def sender(client, telegram_event, *args):
            telegram_event.message = message(text='Telegram branch')
            return True

        self.assertEqual(await deliver_rule(NS(), event, '123', self.rule, sender), [True, True])
        self.assertIs(event.message, original)
        self.assertEqual(self.requests[-1][1]['message'], '正文')

    async def test_original_timestamp_public_link_and_manual_name(self):
        self.event.chat = NS(username='example')
        self.event.message.date = datetime(2026, 12, 4, 0, 0, tzinfo=timezone.utc)
        self.assertTrue(await self.send())
        payload = self.requests[-1][1]
        self.assertEqual(payload['created_at'], 1796342400)
        self.assertIs(type(payload['created_at']), int)
        self.assertEqual(payload['source_url'], 'https://t.me/example/101')
        self.assertEqual(payload['blogger_name'], '行情观察')
        self.rule.webhook_blogger_name = '  '
        with self.assertRaisesRegex(ValueError, '博主名称'):
            await self.send()
        self.assertEqual(len(self.requests), 1)

    async def test_private_user_has_no_source_link_or_invented_timestamp(self):
        self.event.chat_id = 123
        self.event.message.peer_id = types.PeerUser(123)
        self.event.chat = NS(username='private_user')
        self.assertTrue(await self.send())
        self.assertNotIn('source_url', self.requests[-1][1])
        self.assertNotIn('created_at', self.requests[-1][1])

    async def test_homogeneous_albums_and_caption_do_not_change_media_type(self):
        for kind in ('image', 'video'):
            for caption in ('', '正文'):
                with self.subTest(kind=kind, caption=caption):
                    first = message(101, **{'photo' if kind == 'image' else 'video': True})
                    second = message(102, **{'photo' if kind == 'image' else 'video': True})
                    first.grouped_id = second.grouped_id = 999
                    first.date = datetime(2026, 12, 4, tzinfo=timezone.utc)
                    second.date = datetime(2026, 12, 5, tzinfo=timezone.utc)
                    payload = message_payload(self.rule, -100123, [second, first], caption)
                    self.assertEqual(payload['type'], kind)
                    self.assertEqual(payload['message'], caption)
                    self.assertEqual(payload['created_at'], 1796342400)
                    self.assertEqual(payload, message_payload(self.rule, -100123, [first, second], caption))

    async def test_unsupported_attachment_without_text_is_skipped(self):
        self.event.message = message(document=NS(mime_type='application/pdf'))
        self.assertFalse(await self.send())
        self.event.message.text = '文件说明'
        self.assertTrue(await self.send())
        self.assertEqual(self.requests[-1][1]['type'], 'text')

    async def test_client_error_does_not_log_secret_url(self):
        secret = 'https://example.invalid/hook?token=private-value'
        with patch('utils.rule_delivery.send_webhook', AsyncMock(side_effect=ValueError(secret))), \
                self.assertLogs('utils.rule_delivery', level='ERROR') as logs:
            self.assertEqual(await deliver_rule(NS(), self.event, '123', self.rule, AsyncMock(return_value=True)),
                             [True, False])
        self.assertNotIn(secret, '\n'.join(logs.output))


if __name__ == '__main__':
    unittest.main()
