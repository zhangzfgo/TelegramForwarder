"""Shared text editing for live forwarding and the rule preview."""
import re


def apply_replacements(message_text, rule):
    steps, errors = [], []
    if not message_text:
        return message_text, steps, errors
    if rule.is_replace:
        for index, item in enumerate(rule.replace_rules, 1):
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
