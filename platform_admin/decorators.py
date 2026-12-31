"""
Server-side access control decorators for the TaskFlow Platform Admin app.

Strict rules:
- Unauthenticated users are redirected to the standard TaskFlow login page.
- Authenticated non-superusers (including normal users and staff users who
  are NOT superusers) receive HTTP 403 Forbidden.
"""

from functools import wraps
from urllib.parse import quote

from django.conf import settings
from django.shortcuts import redirect, render
from django.urls import reverse


def superuser_required(view_func):
    """Allow access ONLY to authenticated active superusers."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            login_url = reverse(settings.LOGIN_URL)
            next_url = quote(request.get_full_path(), safe='/')
            return redirect(f'{login_url}?next={next_url}')

        if not (request.user.is_active and request.user.is_superuser):
            return render(
                request,
                'platform_admin/403.html',
                {
                    'page_title': 'Access Denied',
                    'page_description': 'Platform Administration is restricted to authorised superusers.',
                },
                status=403,
            )

        return view_func(request, *args, **kwargs)

    return _wrapped
