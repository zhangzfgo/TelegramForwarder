"""Administrator-only editing of existing forwarding routes."""
import hashlib
import hmac
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from sqlalchemy.orm import selectinload

from models.models import ForwardRule, Keyword, ReplaceRule, get_session
from utils.rule_editor import EDIT_FIELDS, PreviewDraft, SaveDraft, editor_data, revision
from utils.rule_preview import preview_text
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
        result['notices'].append('草稿选择用户原生转发，预览保留原文，不执行文字替换和官网尾注。')
    return result
