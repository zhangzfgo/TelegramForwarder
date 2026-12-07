"""Run the real text filters in a disposable process with a time limit."""
import asyncio
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

_slots = threading.BoundedSemaphore(2)


def run_preview(draft_data, include_sender):
    try:
        from utils.rule_editor import PreviewDraft
        from utils.common import check_keywords
        from utils.text_replacements import apply_replacements
        from utils.link_button import configured_link_button

        draft = PreviewDraft.model_validate(draft_data)
        rule = draft.as_rule()
        rule.is_filter_user_info = False
        text = draft.message
        check_text = (draft.sender_text + ':\n' + text) if include_sender and draft.sender_text else text
        allowed = rule.enable_rule and asyncio.run(check_keywords(rule, check_text))
        steps, errors = [], []
        if allowed and rule.use_bot:
            text, steps, errors = apply_replacements(text, rule, skip_website_footer=rule.enable_link_button)
        button = configured_link_button(rule) if allowed and rule.use_bot else None
        return {'allowed': allowed, 'text': text if allowed else '',
                         'link_buttons': [button] if button else [],
                         'steps': steps, 'errors': errors,
                         'reason': ('通过文本过滤' if allowed else
                                    '规则已停用' if not rule.enable_rule else '被黑白名单拦截')}
    except Exception:
        return {'error': '预览失败，请检查表达式及规则配置'}


def preview_text(draft, include_sender=False, timeout=5):
    if not _slots.acquire(blocking=False):
        raise ValueError('预览正在处理其他消息，请稍后重试')
    try:
        # A standalone interpreter avoids re-importing main.py and opening
        # Telegram sessions when the server was itself started with spawn.
        result = subprocess.run(
            [sys.executable, '-m', 'utils.rule_preview'],
            input=json.dumps({'draft': draft.model_dump(mode='json'), 'include_sender': include_sender}),
            capture_output=True, encoding='utf-8', timeout=timeout, check=True,
            cwd=Path(__file__).resolve().parent.parent,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('预览超时，请简化正则表达式后重试') from exc
    except (subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise ValueError('预览进程未能完成，请检查服务日志') from exc
    finally:
        _slots.release()


if __name__ == '__main__':
    sys.stdin.reconfigure(encoding='utf-8')
    sys.stdout.reconfigure(encoding='utf-8')
    payload = json.load(sys.stdin)
    print(json.dumps(run_preview(payload['draft'], payload['include_sender']), ensure_ascii=False))
