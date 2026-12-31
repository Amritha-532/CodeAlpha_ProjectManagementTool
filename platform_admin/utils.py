"""
Shared utility helpers for TaskFlow Platform Administration.
Reuses existing TaskFlow models without schema modifications.
"""

import calendar
import csv
from datetime import date, timedelta

from django.http import HttpResponse
from django.utils import timezone

from projects.models import ActivityLog


ADMIN_ACTION_LABELS = {
    'admin_user_activated': 'Admin: User Activated',
    'admin_user_deactivated': 'Admin: User Deactivated',
    'admin_staff_granted': 'Admin: Staff Granted',
    'admin_staff_revoked': 'Admin: Staff Revoked',
    'admin_user_updated': 'Admin: User Updated',
    'admin_project_updated': 'Admin: Project Status Updated',
    'admin_task_updated': 'Admin: Task Updated',
    'admin_export_csv': 'Admin: CSV Export',
}


def log_admin_action(admin_user, action, description, project=None, task=None):
    """
    Record an administrative action in the existing ActivityLog table with:
    - acting administrator (`user`)
    - action code (`action`)
    - affected record summary (`description`, optional `project` / `task`)
    - timestamp (`created_at`, auto_now_add)
    """
    actor_label = admin_user.get_full_name().strip() or admin_user.username
    full_description = f'[Platform Admin: {actor_label}] {description}'
    return ActivityLog.objects.create(
        user=admin_user,
        action=action[:40],
        description=full_description,
        project=project,
        task=task,
    )


def format_action_label(action_code):
    """Return a human-readable label for both standard and admin ActivityLog actions."""
    if action_code in ADMIN_ACTION_LABELS:
        return ADMIN_ACTION_LABELS[action_code]
    standard = dict(ActivityLog.ACTION_CHOICES)
    if action_code in standard:
        return standard[action_code]
    return str(action_code).replace('_', ' ').title()


def parse_date_range(request, default_key='all'):
    """
    Parse preset range (`7d`, `30d`, `90d`, `6m`, `all`) or explicit
    `date_from` / `date_to` GET params safely.
    Returns dict with `key`, `label`, `start_date`, `end_date`.
    """
    today = timezone.localdate()
    date_from_raw = request.GET.get('date_from', '').strip()
    date_to_raw = request.GET.get('date_to', '').strip()

    if date_from_raw or date_to_raw:
        start_d = None
        end_d = None
        try:
            if date_from_raw:
                start_d = date.fromisoformat(date_from_raw)
        except ValueError:
            start_d = None
        try:
            if date_to_raw:
                end_d = date.fromisoformat(date_to_raw)
        except ValueError:
            end_d = None
        if start_d and end_d and start_d > end_d:
            start_d, end_d = end_d, start_d
        return {
            'key': 'custom',
            'label': 'Custom Range',
            'start_date': start_d,
            'end_date': end_d,
            'date_from': start_d.isoformat() if start_d else '',
            'date_to': end_d.isoformat() if end_d else '',
        }

    range_key = request.GET.get('range', default_key).strip()
    presets = {
        '7d': ('Last 7 Days', today - timedelta(days=6), today),
        '30d': ('Last 30 Days', today - timedelta(days=29), today),
        '90d': ('Last 90 Days', today - timedelta(days=89), today),
        '6m': ('Last 6 Months', today - timedelta(days=179), today),
        'all': ('All Time', None, None),
    }
    if range_key not in presets:
        range_key = 'all'
    label, start_d, end_d = presets[range_key]
    return {
        'key': range_key,
        'label': label,
        'start_date': start_d,
        'end_date': end_d,
        'date_from': start_d.isoformat() if start_d else '',
        'date_to': end_d.isoformat() if end_d else '',
    }


def last_n_months(n=6):
    """Return list of (year, month, label) tuples for the last `n` months including current."""
    today = timezone.localdate()
    result = []
    year, month = today.year, today.month
    for _ in range(n):
        result.append((year, month, f'{calendar.month_abbr[month]} {str(year)[-2:]}'))
        if month == 1:
            year -= 1
            month = 12
        else:
            month -= 1
    result.reverse()
    return result


def build_csv_response(filename, headers, rows):
    """Build a UTF-8 downloadable CSV HttpResponse with formula-injection protection."""
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow(headers)

    def _safe_cell(val):
        text = '' if val is None else str(val)
        if text and text[0] in ('=', '+', '-', '@', '\t', '\r'):
            return f"'{text}"
        return text

    for row in rows:
        writer.writerow([_safe_cell(cell) for cell in row])
    return response
