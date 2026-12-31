"""
Views for TaskFlow Platform Administration (`platform_admin`).
All views enforce @superuser_required on the server side.

Stage 1: Overview & Analytics
Stage 2: User Management, User Detail, Safe Account Actions, CSV Export
"""

import json
import os
import sys

import django
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db.models import Case, Count, ExpressionWrapper, F, FloatField, Q, Sum, Value, When
from django.db.models.functions import TruncMonth
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from projects.models import ActivityLog, Notification, Project, ProjectMembership, ProjectTemplate
from tasks.models import Comment, Subtask, Task, TaskAttachment, TimeEntry
from .decorators import superuser_required
from .utils import (
    ADMIN_ACTION_LABELS,
    build_csv_response,
    format_action_label,
    last_n_months,
    log_admin_action,
    parse_date_range,
)


# ---------- Stage 1: Overview & Analytics ----------

@superuser_required
def overview_view(request):
    """Super Admin Overview Dashboard with 100% live ORM aggregations."""
    today = timezone.localdate()
    date_range = parse_date_range(request, default_key='all')
    start_d = date_range['start_date']
    end_d = date_range['end_date']

    users_qs = User.objects.all()
    projects_qs = Project.objects.all()
    tasks_qs = Task.objects.all()
    activity_qs = ActivityLog.objects.select_related('user', 'project', 'task')

    users_in_range = users_qs
    projects_in_range = projects_qs
    tasks_in_range = tasks_qs
    if start_d:
        users_in_range = users_in_range.filter(date_joined__date__gte=start_d)
        projects_in_range = projects_in_range.filter(created_at__date__gte=start_d)
        tasks_in_range = tasks_in_range.filter(created_at__date__gte=start_d)
        activity_qs = activity_qs.filter(created_at__date__gte=start_d)
    if end_d:
        users_in_range = users_in_range.filter(date_joined__date__lte=end_d)
        projects_in_range = projects_in_range.filter(created_at__date__lte=end_d)
        tasks_in_range = tasks_in_range.filter(created_at__date__lte=end_d)
        activity_qs = activity_qs.filter(created_at__date__lte=end_d)

    user_agg = users_qs.aggregate(
        total=Count('id'),
        active=Count('id', filter=Q(is_active=True)),
        staff=Count('id', filter=Q(is_staff=True)),
        superusers=Count('id', filter=Q(is_superuser=True)),
    )
    project_agg = projects_in_range.aggregate(
        total=Count('id'),
        planned=Count('id', filter=Q(status=Project.STATUS_PLANNED)),
        active=Count('id', filter=Q(status=Project.STATUS_ACTIVE)),
        on_hold=Count('id', filter=Q(status=Project.STATUS_ON_HOLD)),
        completed=Count('id', filter=Q(status=Project.STATUS_COMPLETED)),
    )
    task_agg = tasks_in_range.aggregate(
        total=Count('id'),
        todo=Count('id', filter=Q(status=Task.STATUS_TODO)),
        in_progress=Count('id', filter=Q(status=Task.STATUS_IN_PROGRESS)),
        completed=Count('id', filter=Q(status=Task.STATUS_COMPLETED)),
        overdue=Count('id', filter=Q(due_date__lt=today) & ~Q(status=Task.STATUS_COMPLETED)),
    )

    total_users = user_agg['total'] or 0
    active_users = user_agg['active'] or 0
    active_pct = round((active_users / total_users) * 100) if total_users else 0
    new_users_in_range = users_in_range.count() if (start_d or end_d) else None

    total_tasks = task_agg['total'] or 0
    task_completion_pct = round((task_agg['completed'] / total_tasks) * 100) if total_tasks else 0

    months = last_n_months(6)
    reg_by_month = {
        (row['month'].year, row['month'].month): row['count']
        for row in (
            users_qs.annotate(month=TruncMonth('date_joined'))
            .values('month')
            .annotate(count=Count('id'))
            .order_by('month')
        )
        if row['month']
    }
    reg_labels = [label for _, _, label in months]
    reg_values = [reg_by_month.get((y, m), 0) for y, m, _ in months]

    charts_payload = json.dumps({
        'registrations': {'labels': reg_labels, 'values': reg_values},
        'projectStatus': {
            'labels': ['Planned', 'Active', 'On Hold', 'Completed'],
            'values': [
                project_agg['planned'] or 0,
                project_agg['active'] or 0,
                project_agg['on_hold'] or 0,
                project_agg['completed'] or 0,
            ],
        },
        'taskStatus': {
            'labels': ['To Do', 'In Progress', 'Completed', 'Overdue'],
            'values': [
                task_agg['todo'] or 0,
                task_agg['in_progress'] or 0,
                task_agg['completed'] or 0,
                task_agg['overdue'] or 0,
            ],
        },
    })

    recent_activities = activity_qs[:10]

    return render(request, 'platform_admin/overview.html', {
        'page_title': 'Platform Overview',
        'page_description': 'System-wide health, growth trends, and operational metrics.',
        'active_nav': 'overview',
        'today': today,
        'date_range': date_range,
        'kpis': {
            'total_users': total_users,
            'new_users_in_range': new_users_in_range,
            'active_users': active_users,
            'active_pct': active_pct,
            'staff_count': user_agg['staff'] or 0,
            'superuser_count': user_agg['superusers'] or 0,
            'total_projects': project_agg['total'] or 0,
            'active_projects': project_agg['active'] or 0,
            'completed_projects': project_agg['completed'] or 0,
            'total_tasks': total_tasks,
            'completed_tasks': task_agg['completed'] or 0,
            'overdue_tasks': task_agg['overdue'] or 0,
            'task_completion_pct': task_completion_pct,
        },
        'charts_payload': charts_payload,
        'recent_activities': recent_activities,
    })


# ---------- Stage 2: User Management & User Detail ----------

def _get_filtered_users(request):
    """Shared queryset builder for Users list and CSV export (keeps filters consistent)."""
    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    staff_filter = request.GET.get('staff', '').strip()
    sort_by = request.GET.get('sort', 'joined_desc').strip()

    qs = (
        User.objects.select_related('profile')
        .annotate(
            owned_projects_count=Count('owned_projects', distinct=True),
            shared_projects_count=Count(
                'member_projects',
                filter=~Q(member_projects__owner_id=F('id')),
                distinct=True,
            ),
        )
    )

    if query:
        qs = qs.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
        )
    if status_filter == 'active':
        qs = qs.filter(is_active=True)
    elif status_filter == 'inactive':
        qs = qs.filter(is_active=False)

    if staff_filter == 'staff':
        qs = qs.filter(is_staff=True)
    elif staff_filter == 'non_staff':
        qs = qs.filter(is_staff=False)

    sort_map = {
        'joined_desc': ('-date_joined', 'username'),
        'joined_asc': ('date_joined', 'username'),
        'username_asc': ('username',),
        'username_desc': ('-username',),
    }
    if sort_by not in sort_map:
        sort_by = 'joined_desc'
    qs = qs.order_by(*sort_map[sort_by])

    filters = {
        'q': query,
        'status': status_filter if status_filter in ('active', 'inactive') else '',
        'staff': staff_filter if staff_filter in ('staff', 'non_staff') else '',
        'sort': sort_by,
    }
    filters['has_active'] = bool(filters['q'] or filters['status'] or filters['staff'])
    return qs, filters


@superuser_required
def users_list_view(request):
    """Searchable, filterable, paginated platform user directory (15 per page)."""
    user_summary = User.objects.aggregate(
        total=Count('id'),
        active=Count('id', filter=Q(is_active=True)),
        inactive=Count('id', filter=Q(is_active=False)),
        staff=Count('id', filter=Q(is_staff=True)),
    )

    users_qs, filters = _get_filtered_users(request)
    paginator = Paginator(users_qs, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    for u in page_obj.object_list:
        u.total_projects_count = (u.owned_projects_count or 0) + (u.shared_projects_count or 0)

    return render(request, 'platform_admin/users.html', {
        'page_title': 'User Management',
        'page_description': 'Search, review, and manage platform user accounts safely.',
        'active_nav': 'users',
        'summary': {
            'total': user_summary['total'] or 0,
            'active': user_summary['active'] or 0,
            'inactive': user_summary['inactive'] or 0,
            'staff': user_summary['staff'] or 0,
        },
        'page_obj': page_obj,
        'filters': filters,
        'filtered_count': paginator.count,
    })


@superuser_required
def users_export_csv_view(request):
    """Export filtered platform user metadata safely to CSV (no password hashes/secrets)."""
    users_qs, filters = _get_filtered_users(request)
    rows = []
    for u in users_qs:
        full_name = u.get_full_name().strip() or u.username
        rows.append([
            u.username,
            full_name,
            u.email,
            'Active' if u.is_active else 'Inactive',
            'Staff' if u.is_staff else 'Standard',
            timezone.localtime(u.date_joined).strftime('%Y-%m-%d %H:%M') if u.date_joined else '',
        ])

    log_admin_action(
        request.user,
        'admin_export_csv',
        f'Exported {len(rows)} user record(s) to CSV (filter q="{filters["q"]}", status="{filters["status"]}", staff="{filters["staff"]}").',
    )

    filename = f"taskflow_users_{timezone.localdate().strftime('%Y%m%d')}.csv"
    return build_csv_response(
        filename,
        ['Username', 'Full Name', 'Email', 'Account Status', 'Staff Status', 'Date Joined'],
        rows,
    )


@superuser_required
def user_detail_view(request, user_id):
    """Detailed read-only user profile with projects, tasks, activity, and safe actions."""
    target_user = get_object_or_404(User.objects.select_related('profile'), pk=user_id)
    today = timezone.localdate()

    # Deduplicated accessible projects for target user + their project role
    projects_qs = (
        Project.objects.filter(Q(owner=target_user) | Q(members=target_user))
        .select_related('owner')
        .annotate(
            total_tasks=Count('tasks', distinct=True),
            done_tasks=Count('tasks', filter=Q(tasks__status=Task.STATUS_COMPLETED), distinct=True),
        )
        .distinct()
        .order_by('-created_at')
    )
    role_map = dict(
        ProjectMembership.objects.filter(user=target_user).values_list('project_id', 'role')
    )
    role_labels = dict(ProjectMembership.ROLE_CHOICES)
    user_projects = []
    for proj in projects_qs:
        role_code = (
            ProjectMembership.ROLE_OWNER
            if proj.owner_id == target_user.id
            else role_map.get(proj.id, ProjectMembership.ROLE_MEMBER)
        )
        proj.user_role_label = role_labels.get(role_code, 'Team Member')
        proj.user_role_tone = 'indigo' if role_code == 'owner' else ('info' if role_code == 'manager' else 'neutral')
        user_projects.append(proj)

    # Assigned tasks metrics (single aggregation)
    tasks_qs = Task.objects.filter(assigned_to=target_user).select_related('project').order_by('due_date', '-created_at')
    task_agg = tasks_qs.aggregate(
        total=Count('id'),
        completed=Count('id', filter=Q(status=Task.STATUS_COMPLETED)),
        overdue=Count('id', filter=Q(due_date__lt=today) & ~Q(status=Task.STATUS_COMPLETED)),
    )
    total_tasks = task_agg['total'] or 0
    completed_tasks = task_agg['completed'] or 0
    pending_tasks = max(0, total_tasks - completed_tasks)
    overdue_tasks = task_agg['overdue'] or 0
    completion_pct = round((completed_tasks / total_tasks) * 100) if total_tasks else 0

    recent_tasks = tasks_qs[:10]
    recent_activities = (
        ActivityLog.objects.filter(user=target_user)
        .select_related('project', 'task')[:15]
    )

    is_self = target_user.pk == request.user.pk
    can_manage_account = (not is_self) and (not target_user.is_superuser)

    return render(request, 'platform_admin/user_detail.html', {
        'page_title': target_user.get_full_name().strip() or target_user.username,
        'page_description': f'Account overview, workspace participation, and recent activity for @{target_user.username}.',
        'active_nav': 'users',
        'target_user': target_user,
        'user_projects': user_projects,
        'project_count': len(user_projects),
        'task_stats': {
            'total': total_tasks,
            'completed': completed_tasks,
            'pending': pending_tasks,
            'overdue': overdue_tasks,
            'completion_pct': completion_pct,
        },
        'recent_tasks': recent_tasks,
        'recent_activities': recent_activities,
        'is_self': is_self,
        'can_manage_account': can_manage_account,
    })


@superuser_required
@require_POST
def user_toggle_active_view(request, user_id):
    """Safely activate or deactivate a non-superuser account (never deletes)."""
    target_user = get_object_or_404(User, pk=user_id)

    if target_user.pk == request.user.pk:
        messages.error(request, 'Safety check: you cannot deactivate your own administrator account.')
        return redirect('platform_admin:user_detail', user_id=target_user.pk)

    if target_user.is_superuser:
        messages.error(request, 'Safety check: superuser accounts cannot be activated or deactivated from this dashboard.')
        return redirect('platform_admin:user_detail', user_id=target_user.pk)

    new_state = not target_user.is_active
    target_user.is_active = new_state
    target_user.save(update_fields=['is_active'])

    action_code = 'admin_user_activated' if new_state else 'admin_user_deactivated'
    verb = 'Activated' if new_state else 'Deactivated'
    log_admin_action(
        request.user,
        action_code,
        f'{verb} user account @{target_user.username} (User ID #{target_user.pk}).',
    )
    messages.success(
        request,
        f'Account @{target_user.username} has been {"activated" if new_state else "deactivated"}.',
    )

    next_url = request.POST.get('next', '').strip()
    if next_url.startswith('/platform-admin/'):
        return redirect(next_url)
    return redirect('platform_admin:user_detail', user_id=target_user.pk)


@superuser_required
@require_POST
def user_toggle_staff_view(request, user_id):
    """Safely grant or revoke Django staff flag for non-superuser accounts."""
    target_user = get_object_or_404(User, pk=user_id)

    if target_user.pk == request.user.pk:
        messages.error(request, 'Safety check: you cannot modify your own staff privileges here.')
        return redirect('platform_admin:user_detail', user_id=target_user.pk)

    if target_user.is_superuser:
        messages.error(request, 'Safety check: superuser privileges cannot be changed from this dashboard.')
        return redirect('platform_admin:user_detail', user_id=target_user.pk)

    new_state = not target_user.is_staff
    target_user.is_staff = new_state
    target_user.save(update_fields=['is_staff'])

    action_code = 'admin_staff_granted' if new_state else 'admin_staff_revoked'
    verb = 'Granted staff access to' if new_state else 'Revoked staff access from'
    log_admin_action(
        request.user,
        action_code,
        f'{verb} @{target_user.username} (User ID #{target_user.pk}).',
    )
    messages.success(
        request,
        f'Staff status {"granted to" if new_state else "revoked from"} @{target_user.username}.',
    )

    next_url = request.POST.get('next', '').strip()
    if next_url.startswith('/platform-admin/'):
        return redirect(next_url)
    return redirect('platform_admin:user_detail', user_id=target_user.pk)


# ---------- Stage 3: Project Management & Project Details ----------

def _get_filtered_projects(request):
    """Shared annotated queryset builder for Project Directory and CSV export."""
    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    owner_filter = request.GET.get('owner', '').strip()
    sort_by = request.GET.get('sort', 'created_desc').strip()

    qs = (
        Project.objects.select_related('owner', 'owner__profile')
        .annotate(
            other_members_count=Count(
                'members',
                filter=~Q(members__id=F('owner_id')),
                distinct=True,
            ),
            total_tasks=Count('tasks', distinct=True),
            completed_tasks=Count(
                'tasks',
                filter=Q(tasks__status=Task.STATUS_COMPLETED),
                distinct=True,
            ),
        )
        .annotate(
            progress_pct=Case(
                When(total_tasks=0, then=Value(0.0)),
                default=ExpressionWrapper(
                    (F('completed_tasks') * 100.0) / F('total_tasks'),
                    output_field=FloatField(),
                ),
                output_field=FloatField(),
            )
        )
    )

    if query:
        qs = qs.filter(Q(name__icontains=query) | Q(description__icontains=query))
    if status_filter in dict(Project.STATUS_CHOICES):
        qs = qs.filter(status=status_filter)
    else:
        status_filter = ''
    if owner_filter.isdigit():
        qs = qs.filter(owner_id=int(owner_filter))
    else:
        owner_filter = ''

    sort_map = {
        'created_desc': ('-created_at', 'name'),
        'created_asc': ('created_at', 'name'),
        'deadline_asc': ('due_date', 'name'),
        'deadline_desc': ('-due_date', 'name'),
        'progress_desc': ('-progress_pct', 'name'),
        'progress_asc': ('progress_pct', 'name'),
    }
    if sort_by not in sort_map:
        sort_by = 'created_desc'
    qs = qs.order_by(*sort_map[sort_by])

    filters = {
        'q': query,
        'status': status_filter,
        'owner': owner_filter,
        'sort': sort_by,
        'has_active': bool(query or status_filter or owner_filter),
    }
    return qs, filters


@superuser_required
def projects_list_view(request):
    """Project Directory with KPI summary, search, filters, sorting, and 15/page pagination."""
    today = timezone.localdate()
    summary_agg = Project.objects.aggregate(
        total=Count('id'),
        active=Count('id', filter=Q(status=Project.STATUS_ACTIVE)),
        completed=Count('id', filter=Q(status=Project.STATUS_COMPLETED)),
        overdue=Count('id', filter=Q(due_date__lt=today) & ~Q(status=Project.STATUS_COMPLETED)),
    )

    projects_qs, filters = _get_filtered_projects(request)
    paginator = Paginator(projects_qs, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    for proj in page_obj.object_list:
        proj.team_count = (proj.other_members_count or 0) + 1  # owner + distinct members
        proj.progress_display = round(proj.progress_pct or 0)
        proj.is_overdue_flag = proj.status != Project.STATUS_COMPLETED and proj.due_date < today

    owners = (
        User.objects.filter(owned_projects__isnull=False)
        .distinct()
        .order_by('first_name', 'username')
    )

    return render(request, 'platform_admin/projects.html', {
        'page_title': 'Project Management',
        'page_description': 'Monitor platform projects, owners, team sizes, progress, and deadlines.',
        'active_nav': 'projects',
        'summary': {
            'total': summary_agg['total'] or 0,
            'active': summary_agg['active'] or 0,
            'completed': summary_agg['completed'] or 0,
            'overdue': summary_agg['overdue'] or 0,
        },
        'page_obj': page_obj,
        'filters': filters,
        'filtered_count': paginator.count,
        'owners': owners,
        'status_choices': Project.STATUS_CHOICES,
    })


@superuser_required
def projects_export_csv_view(request):
    """Export filtered project metadata safely to CSV."""
    today = timezone.localdate()
    projects_qs, filters = _get_filtered_projects(request)
    rows = []
    for proj in projects_qs:
        owner_name = proj.owner.get_full_name().strip() or proj.owner.username
        team_count = (proj.other_members_count or 0) + 1
        overdue_label = 'Yes' if (proj.status != Project.STATUS_COMPLETED and proj.due_date < today) else 'No'
        rows.append([
            proj.name,
            owner_name,
            proj.owner.username,
            team_count,
            proj.total_tasks,
            proj.completed_tasks,
            f'{round(proj.progress_pct or 0)}%',
            proj.get_status_display(),
            proj.start_date.strftime('%Y-%m-%d') if proj.start_date else '',
            proj.due_date.strftime('%Y-%m-%d') if proj.due_date else '',
            overdue_label,
        ])

    log_admin_action(
        request.user,
        'admin_export_csv',
        f'Exported {len(rows)} project record(s) to CSV (filter q="{filters["q"]}", status="{filters["status"]}", owner="{filters["owner"]}").',
    )

    filename = f"taskflow_projects_{today.strftime('%Y%m%d')}.csv"
    return build_csv_response(
        filename,
        [
            'Project Name', 'Owner Name', 'Owner Username', 'Team Members',
            'Total Tasks', 'Completed Tasks', 'Progress', 'Status',
            'Start Date', 'Deadline', 'Overdue',
        ],
        rows,
    )


@superuser_required
def project_detail_view(request, project_id):
    """Comprehensive read/govern view for a single project."""
    project = get_object_or_404(
        Project.objects.select_related('owner', 'owner__profile').prefetch_related(
            'members', 'members__profile', 'memberships'
        ),
        pk=project_id,
    )
    today = timezone.localdate()

    # Single-query task statistics
    tasks_qs = project.tasks.select_related('assigned_to', 'assigned_to__profile').order_by('-created_at')
    task_agg = tasks_qs.aggregate(
        total=Count('id'),
        completed=Count('id', filter=Q(status=Task.STATUS_COMPLETED)),
        overdue=Count('id', filter=Q(due_date__lt=today) & ~Q(status=Task.STATUS_COMPLETED)),
    )
    total_tasks = task_agg['total'] or 0
    completed_tasks = task_agg['completed'] or 0
    pending_tasks = max(0, total_tasks - completed_tasks)
    overdue_tasks = task_agg['overdue'] or 0
    progress_pct = round((completed_tasks / total_tasks) * 100) if total_tasks else 0

    # Team members with resolved ProjectMembership roles
    role_map = {m.user_id: m.role for m in project.memberships.all()}
    role_labels = dict(ProjectMembership.ROLE_CHOICES)
    team_users = project.get_team_users()
    team_members = []
    for member in team_users:
        role_code = (
            ProjectMembership.ROLE_OWNER
            if member.id == project.owner_id
            else role_map.get(member.id, ProjectMembership.ROLE_MEMBER)
        )
        tone = 'indigo' if role_code == 'owner' else ('info' if role_code == 'manager' else 'neutral')
        team_members.append({
            'user': member,
            'role_code': role_code,
            'role_label': role_labels.get(role_code, 'Team Member'),
            'role_tone': tone,
        })

    recent_tasks = tasks_qs[:12]
    recent_activities = (
        ActivityLog.objects.filter(project=project)
        .select_related('user', 'task')[:15]
    )

    return render(request, 'platform_admin/project_detail.html', {
        'page_title': project.name,
        'page_description': 'Project metrics, team membership, tasks, and activity log.',
        'active_nav': 'projects',
        'project': project,
        'is_overdue': project.status != Project.STATUS_COMPLETED and project.due_date < today,
        'task_stats': {
            'total': total_tasks,
            'completed': completed_tasks,
            'pending': pending_tasks,
            'overdue': overdue_tasks,
            'progress_pct': progress_pct,
        },
        'team_members': team_members,
        'recent_tasks': recent_tasks,
        'recent_activities': recent_activities,
        'status_choices': Project.STATUS_CHOICES,
    })


@superuser_required
@require_POST
def project_update_status_view(request, project_id):
    """Safely update a project's status (POST + CSRF + ActivityLog audit)."""
    project = get_object_or_404(Project, pk=project_id)
    new_status = request.POST.get('status', '').strip()
    valid_statuses = dict(Project.STATUS_CHOICES)

    if new_status not in valid_statuses:
        messages.error(request, 'Invalid project status selected.')
        return redirect('platform_admin:project_detail', project_id=project.pk)

    if new_status == project.status:
        messages.info(request, f'Project "{project.name}" is already marked as {valid_statuses[new_status]}.')
        return redirect('platform_admin:project_detail', project_id=project.pk)

    old_label = project.get_status_display()
    new_label = valid_statuses[new_status]
    project.status = new_status
    project.save(update_fields=['status', 'updated_at'])

    log_admin_action(
        request.user,
        'admin_project_updated',
        f'Changed status of project "{project.name}" (ID #{project.pk}) from {old_label} to {new_label}.',
        project=project,
    )
    messages.success(request, f'Project "{project.name}" status updated to {new_label}.')
    return redirect('platform_admin:project_detail', project_id=project.pk)


# ---------- Stage 4: Tasks & Analytics, Activity Logs, Platform Settings ----------

def _get_filtered_tasks(request):
    """Shared annotated queryset builder for Tasks & Analytics and CSV export."""
    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    priority_filter = request.GET.get('priority', '').strip()
    project_filter = request.GET.get('project', '').strip()
    assignee_filter = request.GET.get('assigned_to', '').strip()
    recurrence_filter = request.GET.get('recurrence', '').strip()
    sort_by = request.GET.get('sort', 'due_asc').strip()

    qs = (
        Task.objects.select_related('project', 'assigned_to', 'assigned_to__profile', 'created_by')
        .annotate(
            subtask_total_count=Count('subtasks', distinct=True),
            subtask_done_count=Count('subtasks', filter=Q(subtasks__is_completed=True), distinct=True),
            comment_count=Count('comments', distinct=True),
        )
    )

    if query:
        qs = qs.filter(
            Q(title__icontains=query)
            | Q(description__icontains=query)
            | Q(project__name__icontains=query)
            | Q(assigned_to__username__icontains=query)
        )
    if status_filter in dict(Task.STATUS_CHOICES):
        qs = qs.filter(status=status_filter)
    elif status_filter == 'overdue':
        qs = qs.exclude(status=Task.STATUS_COMPLETED).filter(due_date__lt=timezone.localdate())
    else:
        status_filter = ''

    if priority_filter in dict(Task.PRIORITY_CHOICES):
        qs = qs.filter(priority=priority_filter)
    else:
        priority_filter = ''

    if project_filter.isdigit():
        qs = qs.filter(project_id=int(project_filter))
    else:
        project_filter = ''

    if assignee_filter == 'unassigned':
        qs = qs.filter(assigned_to__isnull=True)
    elif assignee_filter.isdigit():
        qs = qs.filter(assigned_to_id=int(assignee_filter))
    else:
        assignee_filter = ''

    if recurrence_filter == 'recurring':
        qs = qs.exclude(recurrence=Task.RECURRENCE_NONE)
    elif recurrence_filter in dict(Task.RECURRENCE_CHOICES):
        qs = qs.filter(recurrence=recurrence_filter)
    else:
        recurrence_filter = ''

    sort_map = {
        'due_asc': ('due_date', '-created_at'),
        'due_desc': ('-due_date', '-created_at'),
        'created_desc': ('-created_at',),
        'created_asc': ('created_at',),
        'title_asc': ('title',),
    }
    if sort_by not in sort_map:
        sort_by = 'due_asc'
    qs = qs.order_by(*sort_map[sort_by])

    filters = {
        'q': query,
        'status': status_filter,
        'priority': priority_filter,
        'project': project_filter,
        'assigned_to': assignee_filter,
        'recurrence': recurrence_filter,
        'sort': sort_by,
        'has_active': bool(
            query or status_filter or priority_filter or project_filter or assignee_filter or recurrence_filter
        ),
    }
    return qs, filters


@superuser_required
def tasks_list_view(request):
    """Tasks & Analytics administration page with real ORM KPIs & 4 Chart.js visualizations."""
    today = timezone.localdate()

    # Global KPI aggregations
    task_agg = Task.objects.aggregate(
        total=Count('id'),
        todo=Count('id', filter=Q(status=Task.STATUS_TODO)),
        in_progress=Count('id', filter=Q(status=Task.STATUS_IN_PROGRESS)),
        completed=Count('id', filter=Q(status=Task.STATUS_COMPLETED)),
        overdue=Count('id', filter=Q(due_date__lt=today) & ~Q(status=Task.STATUS_COMPLETED)),
        recurring=Count('id', filter=~Q(recurrence=Task.RECURRENCE_NONE)),
        prio_high=Count('id', filter=Q(priority=Task.PRIORITY_HIGH)),
        prio_medium=Count('id', filter=Q(priority=Task.PRIORITY_MEDIUM)),
        prio_low=Count('id', filter=Q(priority=Task.PRIORITY_LOW)),
    )
    logged_seconds = TimeEntry.objects.aggregate(total=Sum('duration_seconds'))['total'] or 0
    logged_hours = round(logged_seconds / 3600, 1)

    total_pending = (task_agg['todo'] or 0) + (task_agg['in_progress'] or 0)
    overdue_count = task_agg['overdue'] or 0
    on_track_pending = max(0, total_pending - overdue_count)

    # Monthly completed tasks trend (last 6 months)
    months = last_n_months(6)
    completed_by_month = {
        (row['month'].year, row['month'].month): row['count']
        for row in (
            Task.objects.filter(status=Task.STATUS_COMPLETED, completed_at__isnull=False)
            .annotate(month=TruncMonth('completed_at'))
            .values('month')
            .annotate(count=Count('id'))
            .order_by('month')
        )
        if row['month']
    }
    # Fallback for completed tasks without completed_at set
    fallback_by_month = {
        (row['month'].year, row['month'].month): row['count']
        for row in (
            Task.objects.filter(status=Task.STATUS_COMPLETED, completed_at__isnull=True)
            .annotate(month=TruncMonth('updated_at'))
            .values('month')
            .annotate(count=Count('id'))
            .order_by('month')
        )
        if row['month']
    }
    trend_labels = [label for _, _, label in months]
    trend_values = [
        completed_by_month.get((y, m), 0) + fallback_by_month.get((y, m), 0)
        for y, m, _ in months
    ]

    charts_payload = json.dumps({
        'status': {
            'labels': ['To Do', 'In Progress', 'Completed'],
            'values': [task_agg['todo'] or 0, task_agg['in_progress'] or 0, task_agg['completed'] or 0],
        },
        'priority': {
            'labels': ['High', 'Medium', 'Low'],
            'values': [task_agg['prio_high'] or 0, task_agg['prio_medium'] or 0, task_agg['prio_low'] or 0],
        },
        'monthly': {
            'labels': trend_labels,
            'values': trend_values,
        },
        'overdue': {
            'labels': ['On-Track Pending', 'Overdue Pending', 'Completed'],
            'values': [on_track_pending, overdue_count, task_agg['completed'] or 0],
        },
    })

    tasks_qs, filters = _get_filtered_tasks(request)
    paginator = Paginator(tasks_qs, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    projects = Project.objects.order_by('name')
    users = User.objects.filter(assigned_tasks__isnull=False).distinct().order_by('first_name', 'username')

    return render(request, 'platform_admin/tasks.html', {
        'page_title': 'Tasks & Analytics',
        'page_description': 'Platform-wide task directory, priority insights, completion trends, and overdue monitoring.',
        'active_nav': 'tasks',
        'kpis': {
            'total': task_agg['total'] or 0,
            'todo': task_agg['todo'] or 0,
            'in_progress': task_agg['in_progress'] or 0,
            'completed': task_agg['completed'] or 0,
            'overdue': overdue_count,
            'recurring': task_agg['recurring'] or 0,
            'logged_hours': logged_hours,
        },
        'charts_payload': charts_payload,
        'page_obj': page_obj,
        'filters': filters,
        'filtered_count': paginator.count,
        'projects': projects,
        'assignees': users,
        'status_choices': Task.STATUS_CHOICES,
        'priority_choices': Task.PRIORITY_CHOICES,
    })


@superuser_required
def tasks_export_csv_view(request):
    """Export filtered tasks safely to CSV (respects all active filters)."""
    tasks_qs, filters = _get_filtered_tasks(request)
    rows = []
    for t in tasks_qs:
        assignee_name = (t.assigned_to.get_full_name().strip() or t.assigned_to.username) if t.assigned_to else 'Unassigned'
        rows.append([
            t.title,
            t.project.name,
            assignee_name,
            t.get_priority_display(),
            t.get_status_display(),
            t.get_recurrence_display(),
            t.due_date.strftime('%Y-%m-%d') if t.due_date else '',
            'Yes' if t.is_overdue else 'No',
            f'{t.subtask_done_count}/{t.subtask_total_count}' if t.subtask_total_count else '0/0',
            timezone.localtime(t.completed_at).strftime('%Y-%m-%d %H:%M') if t.completed_at else '',
        ])

    log_admin_action(
        request.user,
        'admin_export_csv',
        f'Exported {len(rows)} task record(s) to CSV (q="{filters["q"]}", status="{filters["status"]}", priority="{filters["priority"]}").',
    )

    filename = f"taskflow_tasks_{timezone.localdate().strftime('%Y%m%d')}.csv"
    return build_csv_response(
        filename,
        [
            'Task Title', 'Project', 'Assigned To', 'Priority', 'Status',
            'Recurrence', 'Due Date', 'Overdue', 'Subtasks', 'Completed At',
        ],
        rows,
    )


@superuser_required
def task_detail_view(request, task_id):
    """Read-only detailed task inspection for superusers (never exposes private file paths)."""
    task = get_object_or_404(
        Task.objects.select_related('project', 'assigned_to', 'assigned_to__profile', 'created_by')
        .prefetch_related('subtasks', 'dependencies', 'dependent_tasks', 'time_entries', 'time_entries__user'),
        pk=task_id,
    )
    comments = task.comments.select_related('user', 'user__profile').order_by('created_at')[:20]
    attachment_agg = task.attachments.aggregate(count=Count('id'), bytes=Sum('file_size'))
    activities = ActivityLog.objects.filter(task=task).select_related('user')[:15]

    return render(request, 'platform_admin/task_detail.html', {
        'page_title': task.title,
        'page_description': f'Task inspection inside {task.project.name}.',
        'active_nav': 'tasks',
        'task': task,
        'comments': comments,
        'comment_total': task.comments.count(),
        'attachment_count': attachment_agg['count'] or 0,
        'attachment_bytes': attachment_agg['bytes'] or 0,
        'activities': activities,
    })


def _get_filtered_activity_logs(request):
    """Shared queryset builder for Activity Logs page and CSV export."""
    query = request.GET.get('q', '').strip()
    scope = request.GET.get('scope', 'all').strip()
    action_filter = request.GET.get('action', '').strip()
    user_filter = request.GET.get('user', '').strip()
    sort_by = request.GET.get('sort', 'newest').strip()
    date_range = parse_date_range(request, default_key='all')

    qs = ActivityLog.objects.select_related('user', 'user__profile', 'project', 'task')

    if query:
        qs = qs.filter(
            Q(description__icontains=query)
            | Q(action__icontains=query)
            | Q(user__username__icontains=query)
            | Q(project__name__icontains=query)
            | Q(task__title__icontains=query)
        )
    if scope == 'admin':
        qs = qs.filter(action__startswith='admin_')
    elif scope == 'platform':
        qs = qs.exclude(action__startswith='admin_')
    else:
        scope = 'all'

    if action_filter:
        qs = qs.filter(action=action_filter)
    if user_filter.isdigit():
        qs = qs.filter(user_id=int(user_filter))
    else:
        user_filter = ''

    if date_range['start_date']:
        qs = qs.filter(created_at__date__gte=date_range['start_date'])
    if date_range['end_date']:
        qs = qs.filter(created_at__date__lte=date_range['end_date'])

    if sort_by == 'oldest':
        qs = qs.order_by('created_at', 'id')
    else:
        sort_by = 'newest'
        qs = qs.order_by('-created_at', '-id')

    filters = {
        'q': query,
        'scope': scope,
        'action': action_filter,
        'user': user_filter,
        'sort': sort_by,
        'date_range': date_range,
        'has_active': bool(
            query
            or scope != 'all'
            or action_filter
            or user_filter
            or date_range['start_date']
            or date_range['end_date']
        ),
    }
    return qs, filters


@superuser_required
def activity_logs_view(request):
    """Comprehensive platform-wide audit & activity log viewer."""
    summary_agg = ActivityLog.objects.aggregate(
        total=Count('id'),
        admin_count=Count('id', filter=Q(action__startswith='admin_')),
        platform_count=Count('id', filter=~Q(action__startswith='admin_')),
    )

    logs_qs, filters = _get_filtered_activity_logs(request)
    paginator = Paginator(logs_qs, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    # Build distinct action choices from both standard & admin actions
    action_codes = sorted(
        set(dict(ActivityLog.ACTION_CHOICES).keys())
        | set(ADMIN_ACTION_LABELS.keys())
        | set(ActivityLog.objects.values_list('action', flat=True).distinct())
    )
    action_choices = [(code, format_action_label(code)) for code in action_codes]
    actors = User.objects.filter(activity_logs__isnull=False).distinct().order_by('first_name', 'username')

    return render(request, 'platform_admin/activity.html', {
        'page_title': 'Activity Logs',
        'page_description': 'Platform-wide audit trail distinguishing administrator actions from regular activity.',
        'active_nav': 'activity',
        'summary': {
            'total': summary_agg['total'] or 0,
            'admin': summary_agg['admin_count'] or 0,
            'platform': summary_agg['platform_count'] or 0,
        },
        'page_obj': page_obj,
        'filters': filters,
        'filtered_count': paginator.count,
        'action_choices': action_choices,
        'actors': actors,
    })


@superuser_required
def activity_export_csv_view(request):
    """Export filtered ActivityLog entries safely to CSV."""
    logs_qs, filters = _get_filtered_activity_logs(request)
    rows = []
    for act in logs_qs:
        actor_name = (act.user.get_full_name().strip() or act.user.username) if act.user else 'System'
        actor_username = act.user.username if act.user else ''
        source = 'Admin' if str(act.action).startswith('admin_') else 'Platform'
        affected = act.task.title if act.task else (act.project.name if act.project else '—')
        rows.append([
            timezone.localtime(act.created_at).strftime('%Y-%m-%d %H:%M:%S'),
            source,
            actor_name,
            actor_username,
            format_action_label(act.action),
            affected,
            act.description,
        ])

    log_admin_action(
        request.user,
        'admin_export_csv',
        f'Exported {len(rows)} activity log entry/entries to CSV (scope="{filters["scope"]}", q="{filters["q"]}").',
    )

    filename = f"taskflow_activity_{timezone.localdate().strftime('%Y%m%d')}.csv"
    return build_csv_response(
        filename,
        ['Timestamp', 'Source', 'Actor Name', 'Actor Username', 'Action', 'Affected Record', 'Description'],
        rows,
    )


@superuser_required
def settings_overview_view(request):
    """
    Strictly read-only Platform Settings & System Health overview.
    NEVER exposes SECRET_KEY, passwords, email credentials, hashes, tokens,
    or private attachment file paths.
    """
    user_agg = User.objects.aggregate(
        total=Count('id'),
        active=Count('id', filter=Q(is_active=True)),
        inactive=Count('id', filter=Q(is_active=False)),
        staff=Count('id', filter=Q(is_staff=True)),
        superusers=Count('id', filter=Q(is_superuser=True)),
    )
    proj_agg = Project.objects.aggregate(
        total=Count('id'),
        active=Count('id', filter=Q(status=Project.STATUS_ACTIVE)),
        completed=Count('id', filter=Q(status=Project.STATUS_COMPLETED)),
    )
    task_agg = Task.objects.aggregate(
        total=Count('id'),
        completed=Count('id', filter=Q(status=Task.STATUS_COMPLETED)),
        recurring=Count('id', filter=~Q(recurrence=Task.RECURRENCE_NONE)),
    )
    storage_agg = TaskAttachment.objects.aggregate(
        file_count=Count('id'),
        total_bytes=Sum('file_size'),
    )
    total_bytes = storage_agg['total_bytes'] or 0
    max_file_bytes = getattr(settings, 'TASK_ATTACHMENT_MAX_BYTES', 10 * 1024 * 1024)
    user_quota_bytes = getattr(settings, 'USER_UPLOAD_QUOTA_BYTES', 50 * 1024 * 1024)
    allowed_exts = sorted(getattr(settings, 'TASK_ATTACHMENT_ALLOWED_EXTENSIONS', set()))

    # Safe database engine label (never expose connection strings or paths)
    raw_engine = settings.DATABASES.get('default', {}).get('ENGINE', '')
    if 'sqlite' in raw_engine:
        db_engine_label = 'SQLite 3'
    elif 'postgresql' in raw_engine:
        db_engine_label = 'PostgreSQL'
    elif 'mysql' in raw_engine:
        db_engine_label = 'MySQL'
    else:
        db_engine_label = 'Django ORM Backend'

    # Safe mailer status (never expose SMTP username or password!)
    mailer_backend = getattr(settings, 'MAILERS', {}).get('default', {}).get('BACKEND', '')
    email_mode = 'SMTP Configured' if 'smtp' in mailer_backend.lower() else 'Console (Development)'

    templates = ProjectTemplate.objects.all()
    template_items = [
        {
            'name': tpl.name,
            'category': tpl.category,
            'duration_days': tpl.default_duration_days,
            'task_count': len(tpl.suggested_tasks) if isinstance(tpl.suggested_tasks, list) else 0,
        }
        for tpl in templates
    ]

    return render(request, 'platform_admin/settings.html', {
        'page_title': 'Platform Settings',
        'page_description': 'Read-only system health, statistics, storage quotas, and project templates.',
        'active_nav': 'settings',
        'platform_info': {
            'name': 'TaskFlow Project Management Platform',
            'django_version': django.get_version(),
            'python_version': f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}',
            'environment': 'Development (DEBUG=True)' if settings.DEBUG else 'Production (DEBUG=False)',
            'is_debug': settings.DEBUG,
            'time_zone': settings.TIME_ZONE,
            'language_code': settings.LANGUAGE_CODE,
            'db_engine': db_engine_label,
            'email_mode': email_mode,
        },
        'stats': {
            'users_total': user_agg['total'] or 0,
            'users_active': user_agg['active'] or 0,
            'users_inactive': user_agg['inactive'] or 0,
            'users_staff': user_agg['staff'] or 0,
            'users_superusers': user_agg['superusers'] or 0,
            'projects_total': proj_agg['total'] or 0,
            'projects_active': proj_agg['active'] or 0,
            'projects_completed': proj_agg['completed'] or 0,
            'tasks_total': task_agg['total'] or 0,
            'tasks_completed': task_agg['completed'] or 0,
            'tasks_recurring': task_agg['recurring'] or 0,
            'comments_total': Comment.objects.count(),
            'subtasks_total': Subtask.objects.count(),
            'notifications_unread': Notification.objects.filter(is_read=False).count(),
            'active_timers': TimeEntry.objects.filter(is_running=True).count(),
        },
        'storage': {
            'file_count': storage_agg['file_count'] or 0,
            'total_bytes': total_bytes,
            'max_file_bytes': max_file_bytes,
            'user_quota_bytes': user_quota_bytes,
            'allowed_extensions': allowed_exts,
        },
        'security_config': {
            'session_httponly': bool(getattr(settings, 'SESSION_COOKIE_HTTPONLY', False)),
            'session_secure': bool(getattr(settings, 'SESSION_COOKIE_SECURE', False)),
            'csrf_secure': bool(getattr(settings, 'CSRF_COOKIE_SECURE', False)),
            'allowed_hosts_count': len(settings.ALLOWED_HOSTS),
            'password_validators_count': len(settings.AUTH_PASSWORD_VALIDATORS),
            'login_url': str(settings.LOGIN_URL),
        },
        'template_items': template_items,
    })
