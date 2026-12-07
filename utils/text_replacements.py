"""Shared text editing for live forwarding and the rule preview."""
import re


def is_website_footer(item):
    return (item.pattern in (r'\s{0}\Z', r'\Z')
            and re.fullmatch(r'\n\n官网：[^\r\n]+', (item.content or '').replace(r'\n', '\n')) is not None)


def apply_replacements(message_text, rule, *, skip_website_footer=False):
    steps, errors = [], []
    if not message_text:
        return message_text, steps, errors
    if rule.is_replace:
        for index, item in enumerate(rule.replace_rules, 1):
            if skip_website_footer and is_website_footer(item):
                steps.append({'name': f'替换 {index}（官网改为底部按钮，已跳过）',
                              'pattern': item.pattern, 'matches': 0, 'changed': False})
                continue
            before = message_text
            try:
                if item.pattern == '.*':
                    message_text = item.content or ''
                    count = 1
                else:
                    message_text, count = re.subn(item.pattern, item.content or '', message_text)
                steps.append({'name': f'替换 {index}', 'pattern': item.pattern,
                              'matches': count, 'changed': before != message_text})
                if item.pattern == '.*':
                    break
            except (re.error, IndexError) as exc:
                errors.append(f'替换 {index}: {exc}')
    return message_text, steps, errors
