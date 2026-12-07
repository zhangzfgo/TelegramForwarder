"""Shared link button settings for Telegram delivery and the text preview."""
from urllib.parse import urlsplit


DEFAULT_BUTTON_TEXT = '🔗 访问官网'


def normalize_button_url(value):
    value = value.strip()
    if not value:
        raise ValueError('底部按钮需要填写链接地址')
    if '://' not in value:
        value = 'https://' + value
    try:
        url = urlsplit(value)
        valid = (url.scheme in ('http', 'https') and url.hostname
                 and url.username is None and url.password is None
                 and not any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c == '\\' for c in value))
        url.port
    except ValueError:
        valid = False
    if not valid or len(value) > 2048:
        raise ValueError('按钮链接必须是有效的 HTTP(S) 地址，可省略 https://，不能包含空白或用户名密码')
    return value


def configured_link_button(rule):
    if not getattr(rule, 'enable_link_button', False):
        return None
    return {'text': getattr(rule, 'link_button_text', '') or DEFAULT_BUTTON_TEXT,
            'url': normalize_button_url(getattr(rule, 'link_button_url', '') or '')}
