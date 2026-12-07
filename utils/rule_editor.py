"""Validated drafts and snapshots for the web rule editor."""
import hashlib
import json
import re
from types import SimpleNamespace
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from enums.enums import ForwardMode
from utils.link_button import DEFAULT_BUTTON_TEXT, normalize_button_url


class DraftModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ReplacementDraft(DraftModel):
    id: int | None = Field(default=None, gt=0)
    pattern: str = Field(min_length=1, max_length=2000)
    content: str = Field(default='', max_length=16000)

    @model_validator(mode='after')
    def valid_regex(self):
        try:
            compiled = re.compile(self.pattern)
            if self.pattern != '.*':
                compiled.sub(self.content, '')  # Also validates backreferences.
        except (re.error, IndexError) as exc:
            raise ValueError(f'替换表达式或替换内容无效：{exc}') from exc
        return self


class KeywordDraft(DraftModel):
    id: int | None = Field(default=None, gt=0)
    keyword: str = Field(min_length=1, max_length=2000)
    is_regex: StrictBool = False
    is_blacklist: StrictBool = True

    @model_validator(mode='after')
    def valid_regex(self):
        if self.is_regex:
            try:
                re.compile(self.keyword)
            except re.error as exc:
                raise ValueError(f'关键词正则无效：{exc}') from exc
        return self


class WebhookSettings(DraftModel):
    enable_webhook: StrictBool = False
    webhook_url: str = Field(default='', max_length=4096)
    webhook_blogger_name: str = Field(default='', max_length=200)
    # None keeps the stored secret; an empty string explicitly clears it.
    webhook_token: str | None = Field(default=None, max_length=4096, repr=False)
    webhook_timeout: int = Field(default=10, strict=True, ge=1, le=60)

    @model_validator(mode='after')
    def valid_webhook(self):
        self.webhook_blogger_name = self.webhook_blogger_name.strip()
        if self.enable_webhook and not self.webhook_blogger_name:
            raise ValueError('启用 Webhook 时必须填写博主名称')
        if self.webhook_token is not None:
            self.webhook_token = self.webhook_token.strip()
            if self.webhook_token and not re.fullmatch(r'[A-Za-z0-9._~+/\-]+=*', self.webhook_token):
                raise ValueError('Token 只需填写接收密钥，不要包含 Bearer 前缀、空白或换行')
        self.webhook_url = self.webhook_url.strip()
        if self.enable_webhook and not self.webhook_url:
            raise ValueError('启用 Webhook 时必须填写接收地址')
        if self.webhook_url:
            try:
                url = urlsplit(self.webhook_url)
                valid = (url.scheme in ('http', 'https') and url.hostname
                         and url.username is None
                         and not url.fragment and not any(c.isspace() for c in self.webhook_url)
                         and not any(ord(c) < 32 or ord(c) == 127 for c in self.webhook_url))
                url.port  # Validate malformed or out-of-range ports as well.
            except ValueError:
                valid = False
            if not valid:
                raise ValueError('Webhook 地址必须是有效的 HTTP(S) URL，且不能包含用户密码或片段')
        return self


class WebhookTestDraft(WebhookSettings):
    enable_webhook: Literal[True] = True
    type: Literal['text', 'image', 'video', 'mixed'] = 'text'


class RuleDraft(WebhookSettings):
    enable_rule: StrictBool
    use_bot: StrictBool
    forward_mode: ForwardMode
    is_replace: StrictBool
    enable_reverse_blacklist: StrictBool
    enable_reverse_whitelist: StrictBool
    enable_delay: StrictBool = False
    delay_seconds: int = Field(default=1, strict=True, ge=0, le=2147483647)
    enable_telegram: StrictBool = True
    enable_link_button: StrictBool = False
    link_button_url: str = Field(default='', max_length=2048)
    link_button_text: str = Field(default=DEFAULT_BUTTON_TEXT, max_length=64)
    replacements: list[ReplacementDraft] = Field(default_factory=list, max_length=200)
    keywords: list[KeywordDraft] = Field(default_factory=list, max_length=500)

    @model_validator(mode='after')
    def valid_collections(self):
        self.link_button_url = self.link_button_url.strip()
        self.link_button_text = self.link_button_text.strip()
        if self.enable_link_button:
            self.link_button_url = normalize_button_url(self.link_button_url)
            if not self.link_button_text or any(ord(c) < 32 or ord(c) == 127 for c in self.link_button_text):
                raise ValueError('按钮文字不能为空，且不能包含换行或控制字符')
        for items, key in (
            (self.replacements, lambda r: (r.pattern, r.content)),
            (self.keywords, lambda k: (k.keyword, k.is_regex, k.is_blacklist)),
        ):
            ids = [r.id for r in items if r.id is not None]
            if len(set(ids)) != len(ids) or len({key(r) for r in items}) != len(items):
                raise ValueError('列表中有重复规则，请合并后保存')
        return self

    def as_rule(self):
        values = self.model_dump()
        values['forward_mode'] = self.forward_mode
        values['replace_rules'] = [SimpleNamespace(**r.model_dump()) for r in self.replacements]
        values['keywords'] = [SimpleNamespace(**k.model_dump()) for k in self.keywords]
        return SimpleNamespace(**values)


class SaveDraft(RuleDraft):
    revision: str = Field(min_length=64, max_length=64)


class CreateRuleDraft(DraftModel):
    source_chat: str = Field(pattern=r'^-?[1-9][0-9]{0,19}$')
    target_chat: str = Field(pattern=r'^-?[1-9][0-9]{0,19}$')
    source_topic_id: int = Field(default=0, strict=True, ge=0, le=2147483647)
    target_topic_id: int = Field(default=0, strict=True, ge=0, le=2147483647)
    enable_rule: StrictBool = True
    use_bot: StrictBool = True


class PreviewDraft(RuleDraft):
    message: str = Field(max_length=16000)
    sender_text: str = Field(default='', max_length=1000)


EDIT_FIELDS = ('enable_rule', 'use_bot', 'forward_mode', 'is_replace',
               'enable_reverse_blacklist', 'enable_reverse_whitelist',
               'enable_delay', 'delay_seconds', 'enable_telegram', 'enable_webhook',
               'enable_link_button', 'link_button_url', 'link_button_text',
               'webhook_url', 'webhook_timeout', 'webhook_token', 'webhook_blogger_name')


def snapshot(rule):
    data = {name: bool(getattr(rule, name)) for name in EDIT_FIELDS
            if name not in ('forward_mode', 'delay_seconds', 'webhook_url', 'webhook_timeout', 'webhook_token', 'webhook_blogger_name',
                            'link_button_url', 'link_button_text')}
    data['link_button_url'] = rule.link_button_url or ''
    data['link_button_text'] = rule.link_button_text or DEFAULT_BUTTON_TEXT
    data['forward_mode'] = rule.forward_mode.value
    data['delay_seconds'] = rule.delay_seconds if rule.delay_seconds is not None else 1
    data['webhook_url'] = rule.webhook_url or ''
    data['webhook_blogger_name'] = rule.webhook_blogger_name or ''
    data['webhook_token'] = None  # Never send stored credentials back to the browser.
    data['webhook_timeout'] = rule.webhook_timeout if rule.webhook_timeout is not None else 10
    data['replacements'] = [{'id': r.id, 'pattern': r.pattern, 'content': r.content or ''}
                            for r in rule.replace_rules]
    data['keywords'] = [{'id': k.id, 'keyword': k.keyword or '', 'is_regex': bool(k.is_regex),
                         'is_blacklist': bool(k.is_blacklist)}
                        for k in sorted(rule.keywords, key=lambda k: k.id)]
    return data


def revision(rule):
    data = snapshot(rule)
    data['webhook_token_digest'] = hashlib.sha256((rule.webhook_token or '').encode()).hexdigest()
    # Include settings which change preview semantics or the displayed destination.
    data['context'] = {name: getattr(rule, name) for name in (
        'source_chat_id', 'target_chat_id', 'source_topic_id', 'target_topic_id',
        'enable_sync', 'is_ai', 'is_keyword_after_ai', 'is_filter_user_info', 'handle_mode',
        'enable_only_push', 'only_rss')}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                     default=lambda v: v.value).encode()).hexdigest()


def editor_data(rule):
    data = snapshot(rule)
    notices = []
    if rule.enable_sync:
        notices.append('此页面仅保存当前规则，不会同步修改其他规则。')
    if not rule.use_bot:
        notices.append('Telegram 原生转发保留原文，文字替换、官网尾注和底部按钮不生效；Webhook 仍按文字替换配置处理。')
    if rule.enable_webhook:
        notices.append('正文预览展示 Telegram 的文字处理结果；Webhook 独立执行关键词过滤和文字替换，用 type 表示媒体类型，不调用 AI。')
    if rule.is_filter_user_info:
        notices.append('已开启发送者信息过滤。预览时请补充发送者信息，否则关键词判断可能与实际不同。')
    if rule.is_ai or rule.is_keyword_after_ai:
        notices.append('预览仅验证 AI 之前的文字过滤和替换，不调用 AI。AI 可能继续改写内容或拦截消息。')
    if rule.handle_mode.value == 'EDIT' or rule.enable_only_push or rule.only_rss:
        notices.append('此规则开启了编辑原文、仅推送或仅 RSS 模式；文本预览不代表一定发送到 Telegram。')
    return {'id': rule.id, 'source': rule.source_label, 'target': rule.target_label,
            'revision': revision(rule), 'draft': data, 'notices': notices,
            'has_webhook_token': bool(rule.webhook_token)}
