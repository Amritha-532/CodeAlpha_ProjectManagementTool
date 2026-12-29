"""
Context processor supplying shared global UI data to all templates:
- unread notification count
- latest 5 notifications for the top navbar dropdown
- current user profile object (including theme preference)
- active running timer for the current user (shown cleanly in navbar)
"""

from .models import Notification


def taskflow_globals(request):
    if not request.user.is_authenticated:
        return {
            'unread_notification_count': 0,
            'navbar_notifications': [],
            'current_user_profile': None,
            'active_user_timer': None,
            'user_theme': 'light',
        }

    from accounts.models import UserProfile
    from tasks.models import TimeEntry

    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    unread_count = Notification.objects.filter(
        recipient=request.user,
        is_read=False,
    ).count()
    navbar_notifications = (
        Notification.objects.filter(recipient=request.user)
        .select_related('related_project', 'related_task')[:5]
    )
    active_timer = (
        TimeEntry.objects.filter(user=request.user, is_running=True)
        .select_related('task', 'task__project')
        .first()
    )

    return {
        'unread_notification_count': unread_count,
        'navbar_notifications': navbar_notifications,
        'current_user_profile': profile,
        'active_user_timer': active_timer,
        'user_theme': profile.theme_preference or 'light',
    }
