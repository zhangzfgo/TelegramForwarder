"""Integration coverage for scoped writes, preview parity and authentication."""
import asyncio
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from telethon.tl import types
from telethon import utils as telegram_utils

from filters.replace_filter import ReplaceFilter
from models.db_operations import DBOperations
from models.models import Base, Chat, ForwardRule, Keyword, ReplaceRule, migrate_db
from rss.app.routes import auth, rules
from rss.main import app
from utils.rule_editor import PreviewDraft
from utils.rule_preview import preview_text
from utils.text_replacements import apply_replacements


AD_PATTERN = r'(?m)^[^\r\n]*(?:xhub888|xstock8)[^\r\n]*(?:\r?\n|$)'
WEBSITE_RULE = {'pattern': r'\s{0}\Z', 'content': r'\n\n官网：https://tradok.cc'}


class RuleEditorTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(engine)
        for module in (auth, rules):
            patcher = patch.object(module, 'get_session', self.sessions)
            patcher.start(); self.addCleanup(patcher.stop)
        patcher = patch.object(auth, 'db_ops', DBOperations())
        patcher.start(); self.addCleanup(patcher.stop)
        patcher = patch.dict('os.environ', {'WEB_ADMIN_USERNAME':'owner', 'WEB_SETUP_TOKEN':'setup-secret'})
        patcher.start(); self.addCleanup(patcher.stop)
        with self.sessions() as session:
            source = Chat(id=1, name='币圈实盘监控', telegram_chat_id='111')
            target = Chat(id=2, name='tradok/同步', telegram_chat_id='222', current_rule_id=5)
            session.add_all([source, target])
            session.add_all([
                ForwardRule(id=5, source_chat_id=1, target_chat_id=2, target_topic_id=10),
                ForwardRule(id=7, source_chat_id=1, target_chat_id=2, target_topic_id=20,
                            is_replace=True, enable_sync=True),
            ])
            session.add_all([
                ReplaceRule(id=41, rule_id=7, pattern='first', content='second'),
                ReplaceRule(id=42, rule_id=7, pattern='second', content='third'),
                ReplaceRule(id=51, rule_id=5, pattern='keep', content='untouched'),
                Keyword(id=61, rule_id=7, keyword='blocked', is_blacklist=True),
            ])
            session.commit()
        self.client = TestClient(app, follow_redirects=False)
        self.addCleanup(self.client.close)

    def login(self):
        response = self.client.post('/register', data={
            'username':'owner', 'password':'test-password', 'confirm_password':'test-password',
            'setup_token':'setup-secret',
        })
        self.assertEqual(response.status_code, 302, response.text)
        response = self.client.get('/rules')
        self.assertEqual(response.status_code, 200)
        self.headers = {'X-CSRF-Token': re.search(r'name="csrf-token" content="([^"]+)"', response.text)[1]}

    def data(self, rule_id=7):
        response = self.client.get(f'/api/rules/{rule_id}')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def save(self, data):
        return self.client.put('/api/rules/7', json={**data['draft'], 'revision':data['revision']}, headers=self.headers)

    def connect_telegram(self):
        source = types.Channel(id=111, title='来源话题群', photo=types.ChatPhotoEmpty(),
                               date=None, forum=True, megagroup=True)
        target = types.Channel(id=222, title='目标话题群', photo=types.ChatPhotoEmpty(),
                               date=None, forum=True, megagroup=True)
        fresh = types.Channel(id=333, title='新来源', photo=types.ChatPhotoEmpty(), date=None)
        entities = {entity.id: entity for entity in (source, target, fresh)}

        async def dialogs():
            for entity in entities.values():
                yield SimpleNamespace(entity=entity, name=entity.title, id=entity.id)

        async def get_entity(peer_id):
            entity_id, _ = telegram_utils.resolve_id(peer_id)
            if entity_id not in entities:
                raise ValueError('聊天不存在')
            return entities[entity_id]

        client = SimpleNamespace(is_connected=lambda: True, iter_dialogs=dialogs,
                                 get_entity=AsyncMock(side_effect=get_entity))
        patcher = patch.object(app.state, 'user_client', client, create=True)
        patcher.start(); self.addCleanup(patcher.stop)
        return client

    def create(self, **changes):
        return self.client.post('/api/rules', headers=self.headers, json={
            'source_chat':'-1000000000111', 'target_chat':'-1000000000222',
            'source_topic_id':17, 'target_topic_id':30, **changes,
        })

    def test_create_chats_and_topic_route_preserves_existing_selection_and_is_editable(self):
        self.login()
        self.connect_telegram()
        response = self.client.get('/api/rule-chats')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()[0], {'id':'-1000000000111', 'name':'来源话题群', 'is_forum':True})
        with patch.object(rules, 'validate_topic', AsyncMock()) as validate:
            response = self.create(enable_rule=False, use_bot=False)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertEqual(validate.await_count, 2)
            self.assertEqual(validate.await_args_list[-1].kwargs, {'destination':True})
        result = response.json()
        self.assertIn('Topic 17', result['source'])
        self.assertIn('Topic 30', result['target'])
        self.assertFalse(result['draft']['enable_rule'])
        self.assertFalse(result['draft']['use_bot'])
        self.assertFalse(result['draft']['enable_delay'])
        self.assertEqual(result['draft']['delay_seconds'], 1)
        self.assertEqual(self.data(result['id']), result)
        with self.sessions() as session:
            self.assertEqual(session.query(Chat).count(), 2)
            self.assertEqual(session.get(Chat, 2).current_rule_id, 5)
            self.assertEqual(session.query(ForwardRule).count(), 3)
        draft = {**result['draft'], 'revision':result['revision'], 'use_bot':True,
                 'is_replace':True, 'replacements':[WEBSITE_RULE.copy()]}
        saved = self.client.put(f"/api/rules/{result['id']}", headers=self.headers, json=draft)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()['draft']['replacements'][0]['pattern'], WEBSITE_RULE['pattern'])

    def test_create_new_chat_defaults_and_first_selection_match_bind(self):
        self.login()
        self.connect_telegram()
        response = self.create(source_chat='-1000000000333', target_chat='-1000000000333',
                               source_topic_id=0, target_topic_id=0)
        self.assertEqual(response.status_code, 201, response.text)
        data = response.json()
        self.assertEqual(data['draft']['forward_mode'], 'whitelist')
        self.assertTrue(data['draft']['enable_rule'])
        self.assertTrue(data['draft']['use_bot'])
        self.assertFalse(data['draft']['enable_delay'])
        self.assertEqual(data['draft']['delay_seconds'], 1)
        with self.sessions() as session:
            chat = session.query(Chat).filter_by(telegram_chat_id='333').one()
            self.assertEqual(chat.current_rule_id, data['id'])
            self.assertEqual(chat.current_add_id, '333')
            self.assertEqual(chat.name, '新来源')

    def test_create_rejects_duplicate_cycles_invalid_topics_and_payload_without_writes(self):
        self.login()
        self.connect_telegram()
        with patch.object(rules, 'validate_topic', AsyncMock()):
            self.assertEqual(self.create(source_topic_id=0, target_topic_id=20).status_code, 409)
            self.assertEqual(self.create(source_chat='-1000000000222', source_topic_id=20,
                                         target_chat='-1000000000111', target_topic_id=0).status_code, 400)
            self.assertEqual(self.create(source_chat='-1000000000333', target_chat='-1000000000333',
                                         source_topic_id=0, target_topic_id=2).status_code, 400)
        with patch.object(rules, 'validate_topic', AsyncMock(side_effect=ValueError('目标话题已关闭'))):
            response = self.create()
            self.assertEqual(response.status_code, 422)
            self.assertIn('目标话题已关闭', response.json()['detail'])
        # A non-forum chat must fail real topic validation.
        self.assertEqual(self.create(source_chat='-1000000000333').status_code, 422)
        for changes in ({'source_topic_id':-1}, {'target_topic_id':2147483648},
                        {'target_topic_id':True}, {'source_topic_id':'17'},
                        {'source_chat':'https://example.com'}, {'enable_rule':'true'},
                        {'revision':'unexpected'}):
            self.assertEqual(self.create(**changes).status_code, 422)
        self.assertEqual(self.create(source_chat='-1000000000999').status_code, 422)
        with self.sessions() as session:
            self.assertEqual(session.query(Chat).count(), 2)
            self.assertEqual(session.query(ForwardRule).count(), 2)

    def test_create_requires_admin_csrf_and_connected_client(self):
        payload = {'source_chat':'-1000000000111', 'target_chat':'-1000000000222'}
        self.assertEqual(self.client.get('/api/rule-chats').status_code, 401)
        self.assertEqual(self.client.post('/api/rules', json=payload).status_code, 401)
        self.login()
        self.assertEqual(self.client.post('/api/rules', json=payload).status_code, 403)
        with patch.object(app.state, 'user_client', None, create=True):
            self.assertEqual(self.client.get('/api/rule-chats').status_code, 503)
            self.assertEqual(self.create().status_code, 503)
        client = self.connect_telegram()
        client.is_connected = lambda: False
        self.assertEqual(self.create().status_code, 503)
        with patch.dict('os.environ', {'WEB_ADMIN_USERNAME':'another-owner'}):
            self.assertEqual(self.client.get('/api/rule-chats').status_code, 403)
            self.assertEqual(self.create().status_code, 403)

    def test_auth_admin_scope_csrf_and_closed_registration(self):
        self.assertEqual(self.client.get('/rules').headers['location'], '/login')
        self.assertEqual(self.client.get('/api/rules').status_code, 401)
        self.assertEqual(self.client.post('/register', data={
            'username':'owner', 'password':'test-password', 'confirm_password':'test-password',
            'setup_token':'wrong',
        }).status_code, 403)
        self.login()
        self.assertEqual(self.client.get('/').headers['location'], '/rules')
        data = self.data()
        self.assertEqual(self.client.put('/api/rules/7', json={**data['draft'], 'revision':data['revision']}).status_code, 403)
        self.assertEqual(self.client.post('/register', data={
            'username':'other', 'password':'test-password', 'confirm_password':'test-password',
        }).status_code, 403)
        with patch.dict('os.environ', {'WEB_ADMIN_USERNAME':'another-owner'}):
            self.assertEqual(self.client.get('/api/rules').status_code, 403)
            self.assertEqual(self.client.get('/rules').status_code, 403)

    def test_save_orders_rules_preserves_ids_and_other_route_and_selection(self):
        self.login()
        data = self.data()
        self.assertIn('Topic 20', data['target'])
        data['draft']['replacements'].reverse()
        data['draft']['replacements'].append({'id':None, 'pattern':AD_PATTERN, 'content':''})
        data['draft']['keywords'][0]['keyword'] = 'new-block'
        data['draft']['replacements'].append(WEBSITE_RULE.copy())
        response = self.save(data)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([r['id'] for r in response.json()['draft']['replacements'][:2]], [42,41])
        with self.sessions() as session:
            self.assertEqual(session.get(Chat, 2).current_rule_id, 5)
            self.assertEqual(session.get(ReplaceRule, 51).content, 'untouched')
            self.assertEqual(session.get(ForwardRule, 7).target_topic_id, 20)
            self.assertEqual(session.get(Keyword, 61).keyword, 'new-block')
            ordered = asyncio.run(DBOperations().get_replace_rules(session, 7))
            self.assertEqual([r.id for r in ordered[:2]], [42,41])
        self.assertEqual(self.save(data).status_code, 409)

    def test_rejects_invalid_patterns_foreign_ids_and_duplicate_rows(self):
        self.login()
        for replacements, status in (
            ([{'pattern':'(', 'content':''}], 422),
            ([{'pattern':'(a)', 'content':r'\2'}], 422),
            ([{'id':51, 'pattern':'steal', 'content':''}], 400),
            ([{'pattern':'a','content':''}, {'pattern':'a','content':''}], 422),
        ):
            data = self.data()
            data['draft']['replacements'] = replacements
            response = self.save(data)
            self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(len(self.data()['draft']['replacements']), 2)

    def test_delay_settings_round_trip_and_only_update_current_rule(self):
        self.login()
        data = self.data()
        self.assertFalse(data['draft']['enable_delay'])
        self.assertEqual(data['draft']['delay_seconds'], 1)
        data['draft'].update(enable_delay=True, delay_seconds=37)
        response = self.save(data)
        self.assertEqual(response.status_code, 200, response.text)
        data = self.data()
        self.assertTrue(data['draft']['enable_delay'])
        self.assertEqual(data['draft']['delay_seconds'], 37)
        with self.sessions() as session:
            self.assertTrue(session.get(ForwardRule, 7).enable_delay)
            self.assertEqual(session.get(ForwardRule, 7).delay_seconds, 37)
            self.assertFalse(session.get(ForwardRule, 5).enable_delay)
            self.assertEqual(session.get(ForwardRule, 5).delay_seconds, 1)
        data['draft']['enable_delay'] = False
        response = self.save(data)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertFalse(response.json()['draft']['enable_delay'])
        self.assertEqual(response.json()['draft']['delay_seconds'], 37)
        data = self.data()
        data['draft'].update(enable_delay=True, delay_seconds=0)
        response = self.save(data)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['draft']['delay_seconds'], 0)

    def test_rejects_invalid_delay_settings_without_saving(self):
        self.login()
        original = self.data()
        for field, value in [('delay_seconds', -1), ('delay_seconds', 1.5),
                             ('delay_seconds', '5'), ('delay_seconds', True),
                             ('delay_seconds', None), ('delay_seconds', 2147483648),
                             ('enable_delay', 'true')]:
            with self.subTest(field=field, value=value):
                data = self.data()
                data['draft'][field] = value
                self.assertEqual(self.save(data).status_code, 422)
        self.assertEqual(self.data(), original)

    def test_concurrent_bot_delay_changes_require_reload(self):
        self.login()
        for field, value in [('enable_delay', True), ('delay_seconds', 19)]:
            with self.subTest(field=field):
                data = self.data()
                with self.sessions() as session:
                    setattr(session.get(ForwardRule, 7), field, value)
                    session.commit()
                self.assertEqual(self.save(data).status_code, 409)
                self.assertEqual(self.data()['draft'][field], value)

    def test_webhook_settings_round_trip_without_changing_telegram_or_other_rules(self):
        self.login()
        original = self.data()
        data = self.data()
        self.assertTrue(data['draft']['enable_telegram'])
        self.assertFalse(data['draft']['enable_webhook'])
        self.assertEqual(data['draft']['webhook_url'], '')
        self.assertEqual(data['draft']['webhook_blogger_name'], '')
        self.assertEqual(data['draft']['webhook_timeout'], 10)
        data['draft'].update(enable_webhook=True,
                             webhook_blogger_name=' 行情观察 ',
                             webhook_url=' https://example.com/hook?token=opaque ',
                             webhook_timeout=25)
        response = self.save(data)
        self.assertEqual(response.status_code, 200, response.text)
        saved = response.json()
        self.assertTrue(saved['draft']['enable_telegram'])
        self.assertTrue(saved['draft']['enable_webhook'])
        self.assertEqual(saved['draft']['webhook_url'], 'https://example.com/hook?token=opaque')
        self.assertEqual(saved['draft']['webhook_timeout'], 25)
        self.assertEqual(saved['draft']['webhook_blogger_name'], '行情观察')
        for key in ('use_bot', 'forward_mode', 'is_replace', 'replacements', 'keywords'):
            self.assertEqual(saved['draft'][key], original['draft'][key])
        data = self.data()
        data['draft']['enable_telegram'] = False
        self.assertEqual(self.save(data).status_code, 200)
        with self.sessions() as session:
            rule = session.get(ForwardRule, 7)
            other = session.get(ForwardRule, 5)
            self.assertFalse(rule.enable_telegram)
            self.assertTrue(rule.enable_webhook)
            self.assertFalse(other.enable_webhook)
            self.assertTrue(other.enable_telegram)
            self.assertEqual(other.webhook_url, '')
            self.assertEqual(other.webhook_blogger_name, '')
        data = self.data()
        data['draft']['enable_webhook'] = False
        self.assertEqual(self.save(data).status_code, 200)
        self.assertEqual(self.data()['draft']['webhook_url'], 'https://example.com/hook?token=opaque')

    def test_invalid_webhook_settings_are_rejected_without_saving(self):
        self.login()
        original = self.data()
        for changes in (
            {'enable_webhook': True}, {'enable_webhook': 'true'}, {'enable_telegram': 0},
            {'enable_webhook': True, 'webhook_url': 'https://example.com/hook', 'webhook_blogger_name': '  '},
            {'webhook_blogger_name': '名' * 201},
            {'webhook_url': 'jsons://example.com/hook'}, {'webhook_url': '/relative'},
            {'webhook_url': 'https://'}, {'webhook_url': 'https://example.com:99999'},
            {'webhook_url': 'https://user:secret@example.com'},
            {'webhook_url': 'https://example.com/#fragment'},
            {'webhook_url': 'https://example.com/\nheader'},
            {'webhook_timeout': 0}, {'webhook_timeout': 61}, {'webhook_timeout': True},
            {'webhook_timeout': '10'}, {'webhook_timeout': 1.5},
        ):
            with self.subTest(changes=changes):
                data = self.data()
                data['draft'].update(changes)
                self.assertEqual(self.save(data).status_code, 422)
        self.assertEqual(self.data(), original)

    def test_webhook_concurrent_changes_require_reload(self):
        self.login()
        data = self.data()
        with self.sessions() as session:
            session.get(ForwardRule, 7).webhook_url = 'https://example.com/changed'
            session.commit()
        self.assertEqual(self.save(data).status_code, 409)

    def test_webhook_test_sends_current_draft_and_preserves_database_and_token(self):
        self.login()
        with self.sessions() as session:
            session.get(ForwardRule, 7).webhook_token = 'stored-secret'
            session.commit()
        original = self.data()
        body = {'webhook_blogger_name': ' 草稿博主 ', 'webhook_url': 'https://example.com/draft',
                'webhook_timeout': 12}
        ids = set()
        for kind, token, expected in (
            ('text', None, 'stored-secret'), ('image', 'new-secret', 'new-secret'),
            ('video', '', ''), ('mixed', None, 'stored-secret'),
        ):
            with self.subTest(kind=kind), patch.object(rules, 'post_webhook', AsyncMock(return_value=204)) as sender:
                response = self.client.post('/api/rules/7/webhook/test',
                                            json={**body, 'type': kind, 'webhook_token': token}, headers=self.headers)
                self.assertEqual(response.status_code, 200, response.text)
                url, actual_token, timeout, payload = sender.await_args.args
                self.assertEqual((url, actual_token, timeout), (body['webhook_url'], expected, 12))
                self.assertEqual(set(payload), {'blogger_name', 'message', 'type', 'source', 'event_id', 'created_at'})
                self.assertEqual(payload['blogger_name'], '草稿博主')
                self.assertEqual(payload['message'], '这是一条 Webhook 测试消息')
                self.assertEqual(payload['type'], kind)
                self.assertEqual(payload['source'], 'telegram')
                self.assertIs(type(payload['created_at']), int)
                self.assertTrue(payload['event_id'].startswith('test:rule:7:'))
                ids.add(payload['event_id'])
                self.assertEqual(response.json()['status'], 204)
                self.assertNotIn('stored-secret', response.text)
                self.assertEqual(self.data(), original)
        self.assertEqual(len(ids), 4)
        with self.sessions() as session:
            self.assertEqual(session.get(ForwardRule, 7).webhook_token, 'stored-secret')

    def test_webhook_test_requires_admin_csrf_and_valid_config(self):
        body = {'webhook_url': 'https://example.com/hook', 'webhook_blogger_name': '博主'}
        endpoint = '/api/rules/7/webhook/test'
        self.assertEqual(self.client.post(endpoint, json=body).status_code, 401)
        self.login()
        with patch.object(rules, 'post_webhook', AsyncMock(return_value=200)) as sender:
            self.assertEqual(self.client.post(endpoint, json=body).status_code, 403)
            with patch.dict('os.environ', {'WEB_ADMIN_USERNAME': 'someone-else'}):
                self.assertEqual(self.client.post(endpoint, json=body, headers=self.headers).status_code, 403)
            for changes in ({'webhook_blogger_name': ''}, {'webhook_url': ''}, {'type': 'file'},
                            {'webhook_timeout': 0}, {'enable_webhook': False},
                            {'webhook_token': 'Bearer secret'}, {'webhook_url': '/relative'}):
                with self.subTest(changes=changes):
                    response = self.client.post(endpoint, json={**body, **changes}, headers=self.headers)
                    self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(self.client.post('/api/rules/999/webhook/test', json=body,
                                              headers=self.headers).status_code, 404)
            sender.assert_not_awaited()

    def test_webhook_test_reports_safe_delivery_failure_without_saving(self):
        self.login()
        original = self.data()
        for error in ('Webhook HTTP 401', 'Webhook 请求超时', 'Webhook 连接失败，请检查地址和网络'):
            with self.subTest(error=error), patch.object(rules, 'post_webhook', AsyncMock(side_effect=RuntimeError(error))):
                response = self.client.post('/api/rules/7/webhook/test', headers=self.headers, json={
                    'webhook_blogger_name': '博主', 'webhook_url': 'https://example.com/hook?token=private',
                    'webhook_token': 'secret-token',
                })
                self.assertEqual(response.status_code, 502)
                self.assertEqual(response.json()['detail'], error)
                self.assertNotIn('private', response.text)
                self.assertNotIn('secret-token', response.text)
        self.assertEqual(self.data(), original)

    def test_webhook_token_can_be_set_preserved_rotated_and_cleared_without_readback(self):
        self.login()
        data = self.data()
        self.assertFalse(data['has_webhook_token'])
        self.assertIsNone(data['draft']['webhook_token'])
        for token in ('receiver-secret.abc_123', None, 'rotated-secret'):
            data['draft']['webhook_token'] = token
            response = self.save(data)
            self.assertEqual(response.status_code, 200, response.text)
            data = self.data()
            self.assertTrue(data['has_webhook_token'])
            self.assertIsNone(data['draft']['webhook_token'])
            self.assertNotIn(token or 'receiver-secret.abc_123', response.text)
            with self.sessions() as session:
                expected = 'rotated-secret' if token == 'rotated-secret' else 'receiver-secret.abc_123'
                self.assertEqual(session.get(ForwardRule, 7).webhook_token, expected)
                self.assertEqual(session.get(ForwardRule, 5).webhook_token, '')
        # Concurrent secret rotation invalidates stale drafts too.
        with self.sessions() as session:
            session.get(ForwardRule, 7).webhook_token = 'changed-elsewhere'
            session.commit()
        self.assertEqual(self.save(data).status_code, 409)
        data = self.data()
        data['draft']['webhook_token'] = ''
        self.assertEqual(self.save(data).status_code, 200)
        self.assertFalse(self.data()['has_webhook_token'])
        with self.sessions() as session:
            self.assertEqual(session.get(ForwardRule, 7).webhook_token, '')

    def test_webhook_token_rejects_header_injection_and_bearer_prefix(self):
        self.login()
        original = self.data()
        for token in ('abc\r\nX-Header: injected', 'Bearer abc', 'has space', '密钥', 'x' * 4097):
            data = self.data()
            data['draft']['webhook_token'] = token
            self.assertEqual(self.save(data).status_code, 422)
        self.assertEqual(self.data(), original)

    def test_website_without_http_prefix_can_be_previewed_saved_and_reloaded(self):
        self.login()
        for website in ['tradok.cc', 'www.tradok.cc/about', 't.me/example', '官网.example/中文']:
            with self.subTest(website=website):
                data = self.data()
                footer = {'pattern': r'\s{0}\Z', 'content': rf'\n\n官网：{website}'}
                data['draft']['replacements'] = [footer]
                response = self.client.post('/api/rules/7/preview',
                                            json={**data['draft'], 'message':'正文'},
                                            headers=self.headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['text'], f'正文\n\n官网：{website}')
                response = self.save(data)
                self.assertEqual(response.status_code, 200, response.text)
                saved = self.data()['draft']['replacements'][0]
                self.assertEqual(saved['pattern'], footer['pattern'])
                self.assertEqual(saved['content'], footer['content'])

    def test_existing_website_replacement_is_preserved_on_read_and_save(self):
        self.login()
        with self.sessions() as session:
            session.add(ReplaceRule(rule_id=7, pattern=r'\s{0}\Z', content=r'\n\n官网：https://tradok.cc'))
            session.commit()
        data = self.data()
        self.assertNotIn('footer_url', data['draft'])
        self.assertNotIn('footer_enabled', data['draft'])
        self.assertEqual(len(data['draft']['replacements']), 3)
        original = data['draft']['replacements'][-1]
        self.assertEqual(original['pattern'], WEBSITE_RULE['pattern'])
        self.assertEqual(original['content'], WEBSITE_RULE['content'])
        with self.sessions() as session:
            self.assertEqual(session.query(ReplaceRule).filter_by(rule_id=7).count(), 3)
        response = self.save(data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['draft']['replacements'][-1], original)
        with self.sessions() as session:
            self.assertEqual(session.query(ReplaceRule).filter_by(rule_id=7).count(), 3)

    def test_preview_uses_live_filters_does_not_save_or_send(self):
        self.login()
        data = self.data()
        d = data['draft']
        d['replacements'] = [{'pattern':AD_PATTERN,'content':''}, WEBSITE_RULE.copy()]
        message = '保留正文\n👉 [X币圈社区](https://t.me/xhub888)   [X美股社区](https://t.me/xstock8)'
        response = self.client.post('/api/rules/7/preview', json={**d,'message':message}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertTrue(result['allowed'])
        self.assertEqual(result['text'], '保留正文\n\n\n官网：https://tradok.cc')
        context = SimpleNamespace(rule=PreviewDraft(**d,message=message).as_rule(),
                                  message_text=message, errors=[])
        context.rule.id = 7
        asyncio.run(ReplaceFilter()._process(context))
        self.assertEqual(context.message_text, result['text'])
        self.assertEqual(self.data()['revision'], data['revision'])

    def test_preview_native_forwarding_and_empty_whitelist(self):
        self.login()
        d = self.data()['draft']
        d['use_bot'] = False
        d['replacements'].append(WEBSITE_RULE.copy())
        for mode, allowed in [('blacklist',True),('whitelist',False)]:
            d['forward_mode'] = mode
            response = self.client.post('/api/rules/7/preview',json={**d,'message':'first'},headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['allowed'], allowed)
            self.assertEqual(response.json()['text'], 'first' if allowed else '')
            self.assertEqual(response.json()['steps'], [])

    def test_link_button_round_trip_preview_and_current_rule_scope(self):
        self.login()
        data = self.data()
        self.assertFalse(data['draft']['enable_link_button'])
        data['draft'].update(enable_link_button=True, link_button_url=' example.com/中文#about ',
                             link_button_text=' 打开官网 ')
        data['draft']['replacements'].append(WEBSITE_RULE.copy())
        response = self.save(data)
        self.assertEqual(response.status_code, 200, response.text)
        saved = self.data()
        self.assertTrue(saved['draft']['enable_link_button'])
        self.assertEqual(saved['draft']['link_button_url'], 'https://example.com/中文#about')
        self.assertEqual(saved['draft']['link_button_text'], '打开官网')
        self.assertEqual(saved, response.json())
        self.assertEqual(self.save(data).status_code, 409)
        self.assertFalse(self.data(5)['draft']['enable_link_button'])
        response = self.client.post('/api/rules/7/preview', headers=self.headers,
                                    json={**saved['draft'], 'message': '正文'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['text'], '正文')
        self.assertEqual(response.json()['link_buttons'],
                         [{'text': '打开官网', 'url': 'https://example.com/中文#about'}])
        saved['draft']['enable_link_button'] = False
        self.assertEqual(self.save(saved).status_code, 200)
        response = self.client.post('/api/rules/7/preview', headers=self.headers,
                                    json={**saved['draft'], 'message': '正文'})
        self.assertEqual(response.json()['text'], '正文\n\n官网：https://tradok.cc')
        self.assertEqual(response.json()['link_buttons'], [])

    def test_invalid_link_button_settings_do_not_save(self):
        self.login()
        original = self.data()
        for changes in (
            {'link_button_url': ''}, {'link_button_url': 'https://'},
            {'link_button_url': 'javascript:alert(1)'}, {'link_button_url': 'tg://resolve?domain=example'},
            {'link_button_url': 'https://user@example.com'},
            {'link_button_url': 'https://example.com:99999'}, {'link_button_url': 'https://example.com/\nfoo'},
            {'link_button_url': 'https://example.com\\foo'}, {'link_button_url': 'x' * 2049},
            {'link_button_text': ' '}, {'link_button_text': 'a\nb'}, {'link_button_text': '名' * 65},
            {'enable_link_button': 'true'},
        ):
            with self.subTest(changes=changes):
                data = self.data()
                data['draft'].update(enable_link_button=True, link_button_url='https://example.com')
                data['draft'].update(changes)
                response = self.save(data)
                self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.data(), original)

    def test_concurrent_button_change_requires_reload(self):
        self.login()
        data = self.data()
        with self.sessions() as session:
            session.get(ForwardRule, 7).link_button_text = '新按钮文字'
            session.commit()
        self.assertEqual(self.save(data).status_code, 409)


class TextProcessingTests(unittest.TestCase):
    def test_link_button_migration_defaults_and_idempotency(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with sessionmaker(engine)() as session:
            session.add_all([Chat(id=1, telegram_chat_id='1'), Chat(id=2, telegram_chat_id='2')])
            session.add(ForwardRule(id=7, source_chat_id=1, target_chat_id=2))
            session.add(ReplaceRule(id=41, rule_id=7, **WEBSITE_RULE))
            session.commit()
        with engine.begin() as connection:
            for field in ('enable_link_button', 'link_button_url', 'link_button_text'):
                connection.execute(text(f'ALTER TABLE forward_rules DROP COLUMN {field}'))
        migrate_db(engine)
        migrate_db(engine)
        with sessionmaker(engine)() as session:
            rule = session.get(ForwardRule, 7)
            self.assertFalse(rule.enable_link_button)
            self.assertEqual(rule.link_button_url, '')
            self.assertEqual(rule.link_button_text, '🔗 访问官网')
            self.assertEqual(rule.replace_rules[0].content, WEBSITE_RULE['content'])

    def test_webhook_migration_preserves_old_routes_and_can_run_twice(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with sessionmaker(engine)() as session:
            session.add_all([Chat(id=1, telegram_chat_id='1'), Chat(id=2, telegram_chat_id='2')])
            session.add(ForwardRule(id=7, source_chat_id=1, target_chat_id=2, use_bot=False))
            session.commit()
        with engine.begin() as connection:
            for field in ('enable_telegram', 'enable_webhook', 'webhook_url', 'webhook_timeout', 'webhook_token', 'webhook_blogger_name'):
                connection.execute(text(f'ALTER TABLE forward_rules DROP COLUMN {field}'))
        migrate_db(engine)
        migrate_db(engine)
        with sessionmaker(engine)() as session:
            rule = session.get(ForwardRule, 7)
            self.assertTrue(rule.enable_telegram)
            self.assertFalse(rule.enable_webhook)
            self.assertEqual(rule.webhook_url, '')
            self.assertEqual(rule.webhook_timeout, 10)
            self.assertEqual(rule.webhook_token, '')
            self.assertEqual(rule.webhook_blogger_name, '')
            self.assertFalse(rule.use_bot)
            self.assertEqual((rule.source_chat_id, rule.target_chat_id), (1, 2))

    def test_preview_timeout_and_recovery(self):
        draft = PreviewDraft(enable_rule=True,use_bot=True,forward_mode='blacklist',is_replace=True,
                             enable_reverse_blacklist=False,enable_reverse_whitelist=False,
                             keywords=[],
                             replacements=[{'pattern':'(a+)+b','content':''}],message='a'*10000)
        with self.assertRaisesRegex(ValueError, '超时'):
            preview_text(draft, timeout=2)
        self.assertTrue(preview_text(draft.model_copy(update={'message':'ab'}))['allowed'])

    def test_website_uses_existing_replace_switch_order_and_full_replace_semantics(self):
        draft = PreviewDraft(enable_rule=True,use_bot=True,forward_mode='blacklist',is_replace=True,
                             enable_reverse_blacklist=False,enable_reverse_whitelist=False,
                             keywords=[],
                             replacements=[{'pattern':'.*','content':'新正文'},
                                           WEBSITE_RULE.copy()],message='原文')
        self.assertEqual(apply_replacements(draft.message,draft.as_rule())[0], '新正文')
        draft.is_replace = False
        self.assertEqual(apply_replacements(draft.message,draft.as_rule())[0], '原文')
        draft = PreviewDraft(**{**draft.model_dump(), 'is_replace':True,
                                'replacements':[WEBSITE_RULE.copy()]})
        self.assertEqual(apply_replacements(draft.message,draft.as_rule())[0], '原文\n\n官网：https://tradok.cc')

    def test_additive_migration_preserves_old_data_and_is_idempotent(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with sessionmaker(engine)() as session:
            session.add_all([Chat(id=1,telegram_chat_id='1',name='source'),
                             Chat(id=2,telegram_chat_id='2',name='target')])
            session.add(ForwardRule(id=7,source_chat_id=1,target_chat_id=2))
            session.add(ReplaceRule(id=41,rule_id=7,pattern='old',content='keep'))
            session.commit()
        with engine.begin() as connection:
            connection.execute(text('ALTER TABLE replace_rules DROP COLUMN position'))
        before_columns = {c['name'] for c in inspect(engine).get_columns('forward_rules')}
        migrate_db(engine)
        migrate_db(engine)
        self.assertEqual({c['name'] for c in inspect(engine).get_columns('forward_rules')}, before_columns)
        self.assertNotIn('footer_enabled', before_columns)
        self.assertNotIn('footer_url', before_columns)
        with engine.connect() as connection:
            self.assertEqual(connection.execute(text('SELECT id,pattern,content,position FROM replace_rules')).one(), (41,'old','keep',None))


if __name__ == '__main__':
    unittest.main()
