"""Template tags and filters for TaskFlow Platform Administration."""

from django import template

from platform_admin.utils import format_action_label

register = template.Library()


@register.filter
def admin_action_label(action_code):
    """Human-readable label for ActivityLog action codes."""
    return format_action_label(action_code)


@register.filter
def admin_action_meta(action_code):
    """Return icon class and badge tone for an ActivityLog action code."""
    code = str(action_code or '')
    if code.startswith('admin_'):
        if 'deactivated' in code or 'revoked' in code:
            return {'icon': 'bi-shield-exclamation', 'tone': 'danger'}
        return {'icon': 'bi-shield-check', 'tone': 'indigo'}
    if 'project' in code or 'template' in code:
        return {'icon': 'bi-folder2-open', 'tone': 'info'}
    if 'member' in code or 'role' in code:
        return {'icon': 'bi-people', 'tone': 'indigo'}
    if 'deleted' in code:
        return {'icon': 'bi-trash', 'tone': 'danger'}
    if 'comment' in code:
        return {'icon': 'bi-chat-left-text', 'tone': 'info'}
    if 'status' in code:
        return {'icon': 'bi-arrow-left-right', 'tone': 'warning'}
    if 'attachment' in code:
        return {'icon': 'bi-paperclip', 'tone': 'neutral'}
    if 'time' in code:
        return {'icon': 'bi-stopwatch', 'tone': 'success'}
    return {'icon': 'bi-check2-circle', 'tone': 'success'}


@register.filter
def format_bytes(num_bytes):
    """Format byte counts into readable B / KB / MB / GB strings."""
    try:
        size = float(num_bytes or 0)
    except (ValueError, TypeError):
        return '0 B'
    if size < 1024:
        return f'{int(size)} B'
    if size < 1024 ** 2:
        return f'{size / 1024:.1f} KB'
    if size < 1024 ** 3:
        return f'{size / (1024 ** 2):.2f} MB'
    return f'{size / (1024 ** 3):.2f} GB'


@register.simple_tag(takes_context=True)
def admin_qs(context, **kwargs):
    """Preserve existing GET params while updating specified keys for pagination/filters."""
    request = context.get('request')
    if not request:
        return ''
    params = request.GET.copy()
    for key, value in kwargs.items():
        if value is None or value == '':
            params.pop(key, None)
        else:
            params[key] = value
    return params.urlencode()
