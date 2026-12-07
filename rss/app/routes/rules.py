"""Administrator-only creation and editing of forwarding routes."""
import asyncio
import hashlib
import hmac
import logging
import os
import time
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from starlette.concurrency import run_in_threadpool
from telethon import utils as telegram_utils

from enums.enums import AddMode, ForwardMode
from models.models import Chat, ForwardRule, Keyword, ReplaceRule, get_session
from utils.rule_editor import CreateRuleDraft, EDIT_FIELDS, PreviewDraft, SaveDraft, WebhookTestDraft, editor_data, revision
from utils.webhook import post_webhook
from utils.rule_preview import preview_text
from utils.rule_selection import selected_rule, select_rule
from utils.topics import creates_route_cycle, validate_topic
from . import auth

logger = logging.getLogger(__name__)
router = APIRouter()
templates = Jinja2Templates(directory='rss/app/templates')


def is_rules_admin(user):
    username = os.getenv('WEB_ADMIN_USERNAME', '').strip()
    return bool(user and username and user.username == username)


def csrf_token(request):
    return hmac.new(auth.SECRET_KEY.encode(),
                    request.cookies.get('access_token', '').encode(), hashlib.sha256).hexdigest()


async def require_admin(request: Request, user=Depends(auth.get_current_user)):
    if not user:
        raise HTTPException(status_code=401, detail='登录已过期，请重新登录')
    if not is_rules_admin(user):
        raise HTTPException(status_code=403, detail='仅 WEB_ADMIN_USERNAME 指定的管理员可管理转发规则')
    if request.method not in ('GET', 'HEAD') and not hmac.compare_digest(
            request.headers.get('X-CSRF-Token', ''), csrf_token(request)):
        raise HTTPException(status_code=403, detail='页面验证已过期，请刷新页面重试')
    return user


def rule_query(session):
    return session.query(ForwardRule).options(
        selectinload(ForwardRule.source_chat), selectinload(ForwardRule.target_chat),
        selectinload(ForwardRule.replace_rules), selectinload(ForwardRule.keywords))


def find_rule(session, rule_id):
    rule = rule_query(session).filter(ForwardRule.id == rule_id).first()
    if rule is None:
        raise HTTPException(status_code=404, detail='转发规则不存在，请刷新列表')
    return rule


@router.get('/rules')
async def rules_page(request: Request, user=Depends(auth.get_current_user)):
    if not user:
        return RedirectResponse('/login', status_code=302)
    if not is_rules_admin(user):
        raise HTTPException(status_code=403, detail='请在服务环境变量 WEB_ADMIN_USERNAME 中指定现有管理员账号')
    response = templates.TemplateResponse(request, 'rules_dashboard.html',
                                         {'user': user, 'csrf_token': csrf_token(request)})
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Content-Security-Policy'] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    return response


@router.get('/api/rules')
def list_rules(user=Depends(require_admin)):
    with get_session() as session:
        return [{'id': r.id, 'source': r.source_label, 'target': r.target_label,
                 'enabled': r.enable_rule, 'use_bot': r.use_bot}
                for r in rule_query(session).order_by(ForwardRule.id)]


def telegram_client(request):
    client = getattr(request.app.state, 'user_client', None)
    if client is None or not client.is_connected():
        raise HTTPException(status_code=503, detail='Telegram 用户客户端未连接，请通过主程序启动服务并稍后重试')
    return client


@router.get('/api/rule-chats')
async def list_rule_chats(request: Request, user=Depends(require_admin)):
    client = telegram_client(request)
    try:
        async with asyncio.timeout(30):
            return [{'id': str(telegram_utils.get_peer_id(dialog.entity)),
                     'name': dialog.name or str(dialog.id),
                     'is_forum': bool(getattr(dialog.entity, 'forum', False))}
                    async for dialog in client.iter_dialogs()]
    except Exception as exc:
        logger.exception('网页读取 Telegram 聊天列表失败')
        raise HTTPException(status_code=502, detail='读取 Telegram 聊天列表失败，请稍后重试') from exc


def insert_rule(draft, source, target, username):
    with get_session() as session:
        try:
            session.execute(text('BEGIN IMMEDIATE'))
            chats = []
            for entity in (source, target):
                chat = session.query(Chat).filter_by(telegram_chat_id=str(entity.id)).first()
                if chat is None:
                    chat = Chat(telegram_chat_id=str(entity.id),
                                name=telegram_utils.get_display_name(entity) or 'Private Chat')
                    session.add(chat)
                    session.flush()
                chats.append(chat)
            source_chat, target_chat = chats
            existing = session.query(ForwardRule).all()
            if any(r.source_chat_id == source_chat.id and r.target_chat_id == target_chat.id
                   and r.source_topic_id == draft.source_topic_id
                   and r.target_topic_id == draft.target_topic_id for r in existing):
                raise HTTPException(status_code=409, detail='已存在相同来源、目标和话题的规则，请选择已有规则编辑')
            if creates_route_cycle(existing, source_chat.id, draft.source_topic_id,
                                   target_chat.id, draft.target_topic_id):
                raise HTTPException(status_code=400, detail='该话题映射会形成转发循环，请调整来源或目标话题')
            rule = ForwardRule(source_chat=source_chat, target_chat=target_chat,
                               source_topic_id=draft.source_topic_id,
                               target_topic_id=draft.target_topic_id,
                               enable_rule=draft.enable_rule, use_bot=draft.use_bot)
            # Match /bind: whole-chat self forwarding starts with an empty whitelist.
            if source_chat.id == target_chat.id and not (draft.source_topic_id or draft.target_topic_id):
                rule.forward_mode = ForwardMode.WHITELIST
                rule.add_mode = AddMode.WHITELIST
            session.add(rule)
            session.flush()
            if selected_rule(session, target_chat) is None:
                select_rule(target_chat, rule)
            session.commit()
            result = editor_data(find_rule(session, rule.id))
            logger.info('网页管理员 %s 创建转发规则 %s', username, rule.id)
            return result
        except IntegrityError as exc:
            session.rollback()
            raise HTTPException(status_code=409, detail='规则已存在或聊天信息已变化，请刷新后重试') from exc
        except Exception:
            session.rollback()
            raise


@router.post('/api/rules', status_code=201)
async def create_rule(request: Request, draft: CreateRuleDraft, user=Depends(require_admin)):
    client = telegram_client(request)
    try:
        async with asyncio.timeout(30):
            source = await client.get_entity(int(draft.source_chat))
            target = await client.get_entity(int(draft.target_chat))
            await validate_topic(client, source, draft.source_topic_id)
            await validate_topic(client, target, draft.target_topic_id, destination=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f'无法创建规则：{exc}。请刷新聊天列表并检查话题 ID') from exc
    except Exception as exc:
        logger.exception('网页创建规则时校验 Telegram 聊天失败')
        raise HTTPException(status_code=502, detail='无法校验 Telegram 聊天或话题，请确认账号有访问权限后重试') from exc
    return await run_in_threadpool(insert_rule, draft, source, target, user.username)


@router.get('/api/rules/{rule_id}')
def get_rule(rule_id: int, user=Depends(require_admin)):
    with get_session() as session:
        return editor_data(find_rule(session, rule_id))


@router.put('/api/rules/{rule_id}')
def save_rule(rule_id: int, draft: SaveDraft, user=Depends(require_admin)):
    with get_session() as session:
        try:
            # Avoid overwriting a concurrent bot command or another browser tab.
            session.execute(text('BEGIN IMMEDIATE'))
            rule = find_rule(session, rule_id)
            if draft.revision != revision(rule):
                raise HTTPException(status_code=409, detail='规则已在其他页面或机器人中修改，请重新加载后再保存')
            old_replacements = {r.id for r in rule.replace_rules}
            old_keywords = {k.id for k in rule.keywords}
            if any(r.id is not None and r.id not in old_replacements for r in draft.replacements):
                raise HTTPException(status_code=400, detail='替换规则不属于当前转发规则')
            if any(k.id is not None and k.id not in old_keywords for k in draft.keywords):
                raise HTTPException(status_code=400, detail='关键词不属于当前转发规则')
            for field in EDIT_FIELDS:
                if field == 'webhook_token' and draft.webhook_token is None:
                    continue
                setattr(rule, field, getattr(draft, field))
            # Reinsert retained IDs first to support swapping unique patterns safely.
            for item in list(rule.replace_rules) + list(rule.keywords):
                session.delete(item)
            session.flush()
            rows = [(r, position) for position, r in enumerate(draft.replacements)]
            for retained in (True, False):
                for row, position in rows:
                    if (row.id is not None) == retained:
                        session.add(ReplaceRule(id=row.id, rule_id=rule.id, pattern=row.pattern,
                                                content=row.content, position=position))
                for row in draft.keywords:
                    if (row.id is not None) == retained:
                        session.add(Keyword(rule_id=rule.id, **row.model_dump()))
                session.flush()
            session.commit()
            session.expire_all()
            result = editor_data(find_rule(session, rule_id))
            logger.info('网页管理员 %s 保存转发规则 %s，替换 %s 条，关键词 %s 条',
                        user.username, rule_id, len(draft.replacements), len(draft.keywords))
            return result
        except Exception:
            session.rollback()
            raise


@router.post('/api/rules/{rule_id}/preview')
def preview_rule(rule_id: int, draft: PreviewDraft, user=Depends(require_admin)):
    with get_session() as session:
        rule = find_rule(session, rule_id)
        include_sender = rule.is_filter_user_info
        notices = editor_data(rule)['notices']
    try:
        result = preview_text(draft, include_sender)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if 'error' in result:
        raise HTTPException(status_code=422, detail=result['error'])
    result['notices'] = notices
    if not draft.use_bot:
        result['notices'].append('草稿选择用户原生转发，预览保留原文，文字替换、官网尾注和底部按钮不生效。')
    return result


@router.post('/api/rules/{rule_id}/webhook/test')
async def test_webhook(rule_id: int, draft: WebhookTestDraft, user=Depends(require_admin)):
    with get_session() as session:
        rule = find_rule(session, rule_id)
        token = rule.webhook_token if draft.webhook_token is None else draft.webhook_token
    payload = {
        'blogger_name': draft.webhook_blogger_name,
        'message': '这是一条 Webhook 测试消息',
        'type': draft.type,
        'source': 'telegram',
        'event_id': f'test:rule:{rule_id}:{uuid4().hex}',
        'created_at': int(time.time()),
    }
    try:
        status = await post_webhook(draft.webhook_url, token, draft.webhook_timeout, payload)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return {'status': status, 'event_id': payload['event_id']}
