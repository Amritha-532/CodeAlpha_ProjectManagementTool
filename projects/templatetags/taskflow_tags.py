"""
Reusable template tags and filters for TaskFlow UI components.
"""

from django import template

register = template.Library()


@register.filter
def user_initials(user):
    """Return 1-2 uppercase initials for a Django User."""
    if not user:
        return '?'
    profile = getattr(user, 'profile', None)
    if profile:
        return profile.initials
    full_name = user.get_full_name().strip()
    if full_name:
        parts = full_name.split()
        if len(parts) >= 2:
            return f"{parts[0][0]}{parts[-1][0]}".upper()
        return parts[0][:2].upper()
    return user.username[:2].upper()


@register.filter
def user_avatar_color(user):
    """Return the user's chosen avatar background color."""
    if not user:
        return '#64748B'
    profile = getattr(user, 'profile', None)
    if profile and profile.avatar_color:
        return profile.avatar_color
    return '#6366F1'


@register.filter
def user_display_name(user):
    """Return full name if available, otherwise username."""
    if not user:
        return 'Unassigned'
    full_name = user.get_full_name().strip()
    return full_name if full_name else user.username


@register.simple_tag(takes_context=True)
def querystring_replace(context, **kwargs):
    """Preserve existing GET parameters while updating specific keys."""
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
