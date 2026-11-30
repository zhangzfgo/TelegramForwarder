"""Verify web/client loop sharing without importing main's live Telegram sessions."""
import ast
import asyncio
import logging
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from rss.main import app, serve_web, SharedLoopServer
import uvicorn


class WebStartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_web_server_leaves_process_signal_handlers_to_main(self):
        server = SharedLoopServer(uvicorn.Config(app))
        with patch.object(asyncio.get_running_loop(), 'add_signal_handler') as install:
            server.install_signal_handlers()
        install.assert_not_called()

    async def test_web_uses_active_client_loop_and_stops_before_resources_close(self):
        # Execute the actual startup function in an isolated namespace: importing
        # main.py would create production sessions and initialize the real DB.
        tree = ast.parse(Path('main.py').read_text(encoding='utf-8'))
        startup = next(node for node in tree.body
                       if isinstance(node, ast.AsyncFunctionDef) and node.name == 'start_clients')
        server_started = asyncio.Event()
        events = []
        web_app = SimpleNamespace(state=SimpleNamespace())

        async def disconnected():
            await server_started.wait()

        user_client = SimpleNamespace(start=AsyncMock(),
                                      get_me=AsyncMock(return_value=SimpleNamespace(first_name='User', username='user')),
                                      run_until_disconnected=disconnected)
        bot_client = SimpleNamespace(start=AsyncMock(),
                                     get_me=AsyncMock(return_value=SimpleNamespace(first_name='Bot', username='bot')),
                                     run_until_disconnected=disconnected)
        loop = asyncio.get_running_loop()
        test = self

        class Server:
            should_exit = False

            def __init__(self, config):
                test.assertIs(config.app, web_app)
                test.assertEqual(config.port, 8123)

            async def serve(self):
                test.assertIs(asyncio.get_running_loop(), loop)
                test.assertIs(web_app.state.user_client, user_client)
                server_started.set()
                while not self.should_exit:
                    await asyncio.sleep(0)
                events.append('web stopped')

        async def close_db():
            events.append('db closed')

        operations = SimpleNamespace(close=AsyncMock(side_effect=close_db))
        scheduler = SimpleNamespace(start=AsyncMock(), stop=Mock())
        updater = SimpleNamespace(start=AsyncMock(), stop=Mock())
        namespace = {
            'asyncio':asyncio, 'os':__import__('os'), 'logger':logging.getLogger(__name__),
            'DBOperations':SimpleNamespace(create=AsyncMock(return_value=operations)),
            'user_client':user_client, 'bot_client':bot_client, 'phone_number':None, 'bot_token':None,
            'setup_listeners':AsyncMock(), 'register_bot_commands':AsyncMock(),
            'SummaryScheduler':Mock(return_value=scheduler), 'ChatUpdater':Mock(return_value=updater),
            'rss_app':web_app, 'serve_web':serve_web, 'send_welcome_message':AsyncMock(),
            'SharedLoopServer':Server,
            'uvicorn':SimpleNamespace(Config=lambda app, **kwargs: SimpleNamespace(app=app, **kwargs)),
        }
        module = ast.fix_missing_locations(ast.Module(body=[startup], type_ignores=[]))
        exec(compile(module, 'main.py', 'exec'), namespace)
        with patch.dict('os.environ', {'WEB_ENABLED':'true', 'WEB_PORT':'8123'}):
            await asyncio.wait_for(namespace['start_clients'](), timeout=3)
        self.assertEqual(events, ['web stopped', 'db closed'])
        self.assertIsNone(web_app.state.user_client)
        scheduler.stop.assert_called_once()
        updater.stop.assert_called_once()

    async def test_web_bind_failure_does_not_exit_forwarder(self):
        for error in (SystemExit(1), RuntimeError('web failure')):
            with self.subTest(error=type(error).__name__):
                server = SimpleNamespace(serve=AsyncMock(side_effect=error))
                with self.assertLogs('rss.main', level='ERROR'):
                    await serve_web(server)
                server.serve.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
