"""
Views for the TaskFlow dashboard (advanced analytics), projects CRUD, RBAC
membership management, project templates, team workload, reports/exports,
global search, and notifications centre.
"""

import calendar
import json
from datetime import timedelta
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from tasks.models import Subtask, Task
from .forms import AddMemberForm, ProjectForm, TemplateCustomizeForm
from .models import ActivityLog, Notification, Project, ProjectMembership, ProjectTemplate
from .reports import build_pdf_report, csv_response
from .utils import (
    create_notification,
    ensure_default_templates,
    generate_due_recurring_tasks,
    get_accessible_projects,
    log_activity,
    sync_project_memberships,
    sync_upcoming_deadline_notifications,
)


def _last_n_months(n=6):
    """Return list of (year, month, label) tuples for the last `n` months including current."""
    today = timezone.localdate()
    result = []
    y, m = today.year, today.month
    for _ in range(n):
        result.append((y, m, f"{calendar.month_abbr[m]} {str(y)[-2:]}"))
        if m == 1:
            y -= 1
            m = 12
        else:
            m -= 1
    result.reverse()
    return result


@login_required
def dashboard_view(request):
    """Advanced analytics dashboard with 100% live database metrics & date filters."""
    accessible_projects = get_accessible_projects(request.user)
    generate_due_recurring_tasks(accessible_projects)
    sync_upcoming_deadline_notifications(request.user)

    today = timezone.localdate()
    range_filter = request.GET.get('range', 'all').strip()
    date_cutoff = None
    if range_filter == '30d':
        date_cutoff = today - timedelta(days=30)
    elif range_filter == '90d':
        date_cutoff = today - timedelta(days=90)
    elif range_filter == '6m':
        date_cutoff = today - timedelta(days=180)
    else:
        range_filter = 'all'

    all_tasks = Task.objects.filter(project__in=accessible_projects).select_related(
        'project', 'assigned_to', 'assigned_to__profile'
    )
    filtered_tasks = all_tasks.filter(created_at__date__gte=date_cutoff) if date_cutoff else all_tasks

    # Project stats
    total_projects = accessible_projects.count()
    active_projects = accessible_projects.filter(status=Project.STATUS_ACTIVE).count()

    # Task stats
    total_tasks = filtered_tasks.count()
    todo_tasks = filtered_tasks.filter(status=Task.STATUS_TODO).count()
    in_progress_tasks = filtered_tasks.filter(status=Task.STATUS_IN_PROGRESS).count()
    completed_tasks = filtered_tasks.filter(status=Task.STATUS_COMPLETED).count()
    pending_tasks = total_tasks - completed_tasks
    overdue_tasks = filtered_tasks.exclude(status=Task.STATUS_COMPLETED).filter(due_date__lt=today).count()
    overall_completion = round((completed_tasks / total_tasks) * 100) if total_tasks else 0

    # Priority distribution
    prio_high = filtered_tasks.filter(priority=Task.PRIORITY_HIGH).count()
    prio_medium = filtered_tasks.filter(priority=Task.PRIORITY_MEDIUM).count()
    prio_low = filtered_tasks.filter(priority=Task.PRIORITY_LOW).count()

    # Monthly completed tasks & trend (last 6 months from real DB rows)
    months = _last_n_months(6)
    monthly_labels = []
    monthly_completed = []
    for y, m, label in months:
        monthly_labels.append(label)
        cnt = all_tasks.filter(status=Task.STATUS_COMPLETED).filter(
            Q(completed_at__year=y, completed_at__month=m)
            | Q(completed_at__isnull=True, updated_at__year=y, updated_at__month=m)
        ).count()
        monthly_completed.append(cnt)

    # Project overview list (top 5)
    overview_projects = (
        accessible_projects.annotate(
            total_tasks=Count('tasks', distinct=True),
            done_tasks=Count('tasks', filter=Q(tasks__status=Task.STATUS_COMPLETED), distinct=True),
        )
        .order_by('due_date')[:6]
    )

    # Project progress comparison chart
    proj_compare_labels = [p.name[:22] + ('…' if len(p.name) > 22 else '') for p in overview_projects]
    proj_compare_values = [
        round((p.done_tasks / p.total_tasks) * 100) if p.total_tasks else 0
        for p in overview_projects
    ]

    # Team productivity snapshot (top 5 members by completed tasks)
    team_productivity = (
        User.objects.filter(
            Q(id=request.user.id)
            | Q(owned_projects__in=accessible_projects)
            | Q(member_projects__in=accessible_projects)
        )
        .select_related('profile')
        .distinct()
        .annotate(
            assigned_count=Count('assigned_tasks', filter=Q(assigned_tasks__project__in=accessible_projects), distinct=True),
            completed_count=Count(
                'assigned_tasks',
                filter=Q(assigned_tasks__project__in=accessible_projects, assigned_tasks__status=Task.STATUS_COMPLETED),
                distinct=True,
            ),
        )
        .order_by('-completed_count', 'first_name')[:5]
    )

    # Recently completed tasks
    recently_completed = (
        all_tasks.filter(status=Task.STATUS_COMPLETED)
        .order_by('-completed_at', '-updated_at')[:5]
    )

    recent_activities = (
        ActivityLog.objects.filter(project__in=accessible_projects)
        .select_related('user', 'user__profile', 'project', 'task')[:8]
    )
    upcoming_deadlines = (
        all_tasks.exclude(status=Task.STATUS_COMPLETED)
        .order_by('due_date', 'priority')[:6]
    )

    hour = timezone.localtime().hour
    if hour < 12:
        greeting = 'Good morning'
    elif hour < 17:
        greeting = 'Good afternoon'
    else:
        greeting = 'Good evening'

    charts_payload = {
        'status': {'labels': ['To Do', 'In Progress', 'Completed'], 'values': [todo_tasks, in_progress_tasks, completed_tasks]},
        'priority': {'labels': ['High', 'Medium', 'Low'], 'values': [prio_high, prio_medium, prio_low]},
        'monthly': {'labels': monthly_labels, 'values': monthly_completed},
        'projects': {'labels': proj_compare_labels, 'values': proj_compare_values},
    }

    return render(request, 'projects/dashboard.html', {
        'page_title': 'Dashboard',
        'greeting': greeting,
        'range_filter': range_filter,
        'stats': {
            'total_projects': total_projects,
            'active_projects': active_projects,
            'total_tasks': total_tasks,
            'completed_tasks': completed_tasks,
            'pending_tasks': pending_tasks,
            'overdue_tasks': overdue_tasks,
            'todo_tasks': todo_tasks,
            'in_progress_tasks': in_progress_tasks,
            'overall_completion': overall_completion,
        },
        'overview_projects': overview_projects,
        'recent_activities': recent_activities,
        'upcoming_deadlines': upcoming_deadlines,
        'recently_completed': recently_completed,
        'team_productivity': team_productivity,
        'charts_payload': charts_payload,
        'today': today,
    })


@login_required
def project_list_view(request):
    """Display all projects accessible to the logged-in user with filters and Grid/List toggle."""
    projects = get_accessible_projects(request.user).annotate(
        total_tasks=Count('tasks', distinct=True),
        done_tasks=Count('tasks', filter=Q(tasks__status=Task.STATUS_COMPLETED), distinct=True),
    )

    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    sort_by = request.GET.get('sort', 'deadline_asc').strip()
    view_mode = request.GET.get('view', 'grid').strip()

    if query:
        projects = projects.filter(Q(name__icontains=query) | Q(description__icontains=query))
    if status_filter in dict(Project.STATUS_CHOICES):
        projects = projects.filter(status=status_filter)

    sort_map = {
        'deadline_asc': 'due_date',
        'deadline_desc': '-due_date',
        'newest': '-created_at',
        'name': 'name',
    }
    projects = projects.order_by(sort_map.get(sort_by, 'due_date'))

    return render(request, 'projects/project_list.html', {
        'page_title': 'My Projects',
        'projects': projects,
        'search_query': query,
        'status_filter': status_filter,
        'sort_by': sort_by,
        'view_mode': view_mode if view_mode in ('grid', 'list') else 'grid',
        'status_choices': Project.STATUS_CHOICES,
    })


@login_required
def project_create_view(request):
    """Create a new project. The creator automatically becomes Project Owner."""
    if request.method == 'POST':
        form = ProjectForm(request.POST, user=request.user)
        if form.is_valid():
            project = form.save(commit=False)
            project.owner = request.user
            project.save()
            form.save_m2m()
            sync_project_memberships(project)

            log_activity(
                user=request.user,
                action='project_created',
                description=f'{request.user.get_full_name() or request.user.username} created project "{project.name}".',
                project=project,
            )
            for member in project.members.all():
                create_notification(
                    recipient=member,
                    message=f'You were added to the new project "{project.name}".',
                    notification_type=Notification.TYPE_MEMBER_ADDED,
                    related_project=project,
                    actor=request.user,
                )

            messages.success(request, f'Project "{project.name}" created successfully!')
            return redirect('projects:project_detail', pk=project.pk)
    else:
        form = ProjectForm(user=request.user)

    return render(request, 'projects/project_create.html', {
        'page_title': 'Create Project',
        'form': form,
        'is_edit': False,
    })


@login_required
def project_templates_view(request):
    """Display available project templates (ensuring defaults exist)."""
    ensure_default_templates()
    templates = ProjectTemplate.objects.all()
    return render(request, 'projects/project_templates.html', {
        'page_title': 'Project Templates',
        'templates': templates,
    })


@login_required
def project_use_template_view(request, pk):
    """Customize a template and create a real project with its tasks and subtasks."""
    ensure_default_templates()
    template = get_object_or_404(ProjectTemplate, pk=pk)
    today = timezone.localdate()

    if request.method == 'POST':
        form = TemplateCustomizeForm(request.POST, user=request.user)
        selected_indices = set(request.POST.getlist('include_tasks'))
        if form.is_valid():
            project = Project.objects.create(
                name=form.cleaned_data['name'],
                description=form.cleaned_data['description'],
                owner=request.user,
                start_date=form.cleaned_data['start_date'],
                due_date=form.cleaned_data['due_date'],
                status=Project.STATUS_ACTIVE,
            )
            members = form.cleaned_data['members']
            if members:
                project.members.add(*members)
            sync_project_memberships(project)

            created_tasks = 0
            for idx, item in enumerate(template.suggested_tasks):
                if str(idx) not in selected_indices:
                    continue
                s_date = project.start_date + timedelta(days=int(item.get('start_offset', 0)))
                d_date = project.start_date + timedelta(days=int(item.get('due_offset', 3)))
                if s_date > project.due_date:
                    s_date = project.due_date
                if d_date > project.due_date:
                    d_date = project.due_date
                if s_date > d_date:
                    s_date = d_date

                task = Task.objects.create(
                    title=item.get('title', 'Untitled Task'),
                    description=item.get('description', ''),
                    project=project,
                    created_by=request.user,
                    priority=item.get('priority', Task.PRIORITY_MEDIUM),
                    status=Task.STATUS_TODO,
                    start_date=s_date,
                    due_date=d_date,
                )
                for order_idx, sub_title in enumerate(item.get('subtasks', [])):
                    Subtask.objects.create(
                        task=task,
                        title=sub_title,
                        created_by=request.user,
                        order=order_idx,
                    )
                created_tasks += 1

            log_activity(
                user=request.user,
                action='template_used',
                description=f'{request.user.get_full_name() or request.user.username} created "{project.name}" from template "{template.name}" ({created_tasks} tasks).',
                project=project,
            )
            for member in project.members.all():
                create_notification(
                    recipient=member,
                    message=f'You were added to "{project.name}" (created from {template.name} template).',
                    notification_type=Notification.TYPE_MEMBER_ADDED,
                    related_project=project,
                    actor=request.user,
                )
            messages.success(request, f'Project "{project.name}" created with {created_tasks} template tasks!')
            return redirect('projects:project_detail', pk=project.pk)
    else:
        form = TemplateCustomizeForm(
            user=request.user,
            initial={
                'name': template.name,
                'description': template.description,
                'start_date': today,
                'due_date': today + timedelta(days=template.default_duration_days),
            },
        )

    return render(request, 'projects/project_template_use.html', {
        'page_title': f'Use Template: {template.name}',
        'template': template,
        'form': form,
    })


@login_required
def project_detail_view(request, pk):
    """Dedicated project workspace with Overview, Board, List, and Members tabs."""
    project = get_object_or_404(
        Project.objects.select_related('owner', 'owner__profile').prefetch_related(
            'members', 'members__profile', 'memberships'
        ),
        pk=pk,
    )
    user_role = project.get_user_role(request.user)
    if user_role is None:
        raise PermissionDenied('You do not have permission to view this project.')

    active_tab = request.GET.get('tab', 'overview')
    if active_tab not in ('overview', 'board', 'list', 'members'):
        active_tab = 'overview'

    all_tasks = project.tasks.select_related('assigned_to', 'assigned_to__profile', 'created_by').prefetch_related(
        'subtasks', 'dependencies', 'time_entries'
    )

    list_query = request.GET.get('q', '').strip()
    list_status = request.GET.get('status', '').strip()
    list_priority = request.GET.get('priority', '').strip()
    filtered_tasks = all_tasks
    if list_query:
        filtered_tasks = filtered_tasks.filter(Q(title__icontains=list_query) | Q(description__icontains=list_query))
    if list_status in dict(Task.STATUS_CHOICES):
        filtered_tasks = filtered_tasks.filter(status=list_status)
    if list_priority in dict(Task.PRIORITY_CHOICES):
        filtered_tasks = filtered_tasks.filter(priority=list_priority)

    todo_tasks = all_tasks.filter(status=Task.STATUS_TODO)
    in_progress_tasks = all_tasks.filter(status=Task.STATUS_IN_PROGRESS)
    completed_tasks = all_tasks.filter(status=Task.STATUS_COMPLETED)

    # Team members with RBAC role and per-project task counts
    sync_project_memberships(project)
    role_map = {m.user_id: m.role for m in project.memberships.all()}
    role_labels = dict(ProjectMembership.ROLE_CHOICES)
    team_members_qs = project.get_team_users().annotate(
        project_assigned=Count('assigned_tasks', filter=Q(assigned_tasks__project=project), distinct=True),
        project_completed=Count(
            'assigned_tasks',
            filter=Q(assigned_tasks__project=project, assigned_tasks__status=Task.STATUS_COMPLETED),
            distinct=True,
        ),
    )
    team_members = []
    for member in team_members_qs:
        role_code = ProjectMembership.ROLE_OWNER if member.id == project.owner_id else role_map.get(member.id, ProjectMembership.ROLE_MEMBER)
        member.project_role = role_code
        member.project_role_label = role_labels.get(role_code, 'Team Member')
        team_members.append(member)

    activities = project.activities.select_related('user', 'user__profile', 'task')[:15]
    is_owner = user_role == ProjectMembership.ROLE_OWNER
    can_manage = project.can_manage_project(request.user)
    add_member_form = AddMemberForm(project=project) if is_owner else None

    return render(request, 'projects/project_detail.html', {
        'page_title': project.name,
        'project': project,
        'active_tab': active_tab,
        'user_role': user_role,
        'is_owner': is_owner,
        'can_manage': can_manage,
        'todo_tasks': todo_tasks,
        'in_progress_tasks': in_progress_tasks,
        'completed_tasks': completed_tasks,
        'filtered_tasks': filtered_tasks,
        'team_members': team_members,
        'activities': activities,
        'add_member_form': add_member_form,
        'list_query': list_query,
        'list_status': list_status,
        'list_priority': list_priority,
        'status_choices': Task.STATUS_CHOICES,
        'priority_choices': Task.PRIORITY_CHOICES,
        'role_choices': [
            (ProjectMembership.ROLE_MEMBER, 'Team Member'),
            (ProjectMembership.ROLE_MANAGER, 'Project Manager'),
        ],
    })


@login_required
def project_edit_view(request, pk):
    """Edit project details (Project Owner or Project Manager)."""
    project = get_object_or_404(Project, pk=pk)
    if not project.can_manage_project(request.user):
        raise PermissionDenied('Only the project owner or a project manager can edit this project.')

    can_manage_members = project.can_manage_members(request.user)
    previous_member_ids = set(project.members.values_list('id', flat=True))

    if request.method == 'POST':
        form = ProjectForm(
            request.POST,
            instance=project,
            user=request.user,
            allow_members=can_manage_members,
        )
        if form.is_valid():
            updated_project = form.save()
            if can_manage_members:
                sync_project_memberships(updated_project)
                current_member_ids = set(updated_project.members.values_list('id', flat=True))
                removed_ids = previous_member_ids - current_member_ids
                if removed_ids:
                    updated_project.tasks.filter(assigned_to_id__in=removed_ids).update(assigned_to=None)
                    updated_project.memberships.filter(user_id__in=removed_ids).delete()
                added_ids = current_member_ids - previous_member_ids
                for member in User.objects.filter(id__in=added_ids):
                    create_notification(
                        recipient=member,
                        message=f'You were added to the project "{updated_project.name}".',
                        notification_type=Notification.TYPE_MEMBER_ADDED,
                        related_project=updated_project,
                        actor=request.user,
                    )

            for member in updated_project.get_team_users():
                create_notification(
                    recipient=member,
                    message=f'Project "{updated_project.name}" was updated.',
                    notification_type=Notification.TYPE_PROJECT_UPDATED,
                    related_project=updated_project,
                    actor=request.user,
                )

            log_activity(
                user=request.user,
                action='project_updated',
                description=f'{request.user.get_full_name() or request.user.username} updated project "{updated_project.name}".',
                project=updated_project,
            )
            messages.success(request, f'Project "{updated_project.name}" updated successfully.')
            return redirect('projects:project_detail', pk=updated_project.pk)
    else:
        form = ProjectForm(instance=project, user=request.user, allow_members=can_manage_members)

    return render(request, 'projects/project_create.html', {
        'page_title': f'Edit {project.name}',
        'form': form,
        'project': project,
        'is_edit': True,
        'can_manage_members': can_manage_members,
    })


@login_required
@require_POST
def project_delete_view(request, pk):
    """Delete a project (Project Owner only)."""
    project = get_object_or_404(Project, pk=pk)
    if not project.can_manage_members(request.user):
        raise PermissionDenied('Only the project owner can delete this project.')

    name = project.name
    project.delete()
    messages.success(request, f'Project "{name}" has been deleted.')
    return redirect('projects:project_list')


@login_required
@require_POST
def project_add_member_view(request, pk):
    """Add a registered user with a chosen role to a project (Owner only)."""
    project = get_object_or_404(Project, pk=pk)
    if not project.can_manage_members(request.user):
        raise PermissionDenied('Only the project owner can add members.')

    form = AddMemberForm(request.POST, project=project)
    if form.is_valid():
        member = form.cleaned_data['user']
        role = form.cleaned_data['role']
        project.members.add(member)
        ProjectMembership.objects.update_or_create(
            project=project,
            user=member,
            defaults={'role': role},
        )
        member_name = member.get_full_name().strip() or member.username
        role_label = dict(ProjectMembership.ROLE_CHOICES).get(role, 'Team Member')
        log_activity(
            user=request.user,
            action='member_added',
            description=f'{member_name} was added to "{project.name}" as {role_label}.',
            project=project,
        )
        create_notification(
            recipient=member,
            message=f'You have been added to "{project.name}" as {role_label}.',
            notification_type=Notification.TYPE_MEMBER_ADDED,
            related_project=project,
            actor=request.user,
        )
        messages.success(request, f'{member_name} added as {role_label}.')
    else:
        messages.error(request, ' '.join(e for errs in form.errors.values() for e in errs))

    return redirect(f"{reverse('projects:project_detail', args=[project.pk])}?tab=members")


@login_required
@require_POST
def project_update_member_role_view(request, pk, user_id):
    """Update a project member's role (Project Owner only)."""
    project = get_object_or_404(Project, pk=pk)
    if not project.can_manage_members(request.user):
        raise PermissionDenied('Only the project owner can change member roles.')

    member = get_object_or_404(User, pk=user_id)
    if member.id == project.owner_id:
        messages.error(request, 'The project owner role cannot be modified.')
        return redirect(f"{reverse('projects:project_detail', args=[project.pk])}?tab=members")

    new_role = request.POST.get('role', '').strip()
    if new_role not in (ProjectMembership.ROLE_MEMBER, ProjectMembership.ROLE_MANAGER):
        messages.error(request, 'Invalid role selected.')
        return redirect(f"{reverse('projects:project_detail', args=[project.pk])}?tab=members")

    ProjectMembership.objects.update_or_create(
        project=project,
        user=member,
        defaults={'role': new_role},
    )
    role_label = dict(ProjectMembership.ROLE_CHOICES).get(new_role)
    member_name = member.get_full_name().strip() or member.username
    log_activity(
        user=request.user,
        action='role_updated',
        description=f'{member_name}\'s role in "{project.name}" was updated to {role_label}.',
        project=project,
    )
    create_notification(
        recipient=member,
        message=f'Your role in "{project.name}" was updated to {role_label}.',
        notification_type=Notification.TYPE_PROJECT_UPDATED,
        related_project=project,
        actor=request.user,
    )
    messages.success(request, f"{member_name} is now a {role_label}.")
    return redirect(f"{reverse('projects:project_detail', args=[project.pk])}?tab=members")


@login_required
@require_POST
def project_remove_member_view(request, pk, user_id):
    """Remove a member from a project (Owner only)."""
    project = get_object_or_404(Project, pk=pk)
    if not project.can_manage_members(request.user):
        raise PermissionDenied('Only the project owner can remove members.')

    member = get_object_or_404(User, pk=user_id)
    if member.id == project.owner_id:
        messages.error(request, 'The project owner cannot be removed from the project.')
    elif project.members.filter(id=member.id).exists():
        project.members.remove(member)
        project.memberships.filter(user=member).delete()
        project.tasks.filter(assigned_to=member).update(assigned_to=None)
        member_name = member.get_full_name().strip() or member.username
        log_activity(
            user=request.user,
            action='member_removed',
            description=f'{member_name} was removed from "{project.name}".',
            project=project,
        )
        messages.info(request, f'{member_name} was removed from the project.')
    return redirect(f"{reverse('projects:project_detail', args=[project.pk])}?tab=members")


@login_required
def workload_view(request):
    """Dedicated Team Workload page displaying real DB task counts per member."""
    accessible_projects = get_accessible_projects(request.user)
    today = timezone.localdate()
    project_filter = request.GET.get('project', '').strip()

    scoped_projects = accessible_projects
    selected_project = None
    if project_filter.isdigit():
        selected_project = accessible_projects.filter(pk=int(project_filter)).first()
        if selected_project:
            scoped_projects = Project.objects.filter(pk=selected_project.pk)

    members = (
        User.objects.filter(
            Q(owned_projects__in=scoped_projects) | Q(member_projects__in=scoped_projects)
        )
        .select_related('profile')
        .distinct()
        .annotate(
            assigned_count=Count('assigned_tasks', filter=Q(assigned_tasks__project__in=scoped_projects), distinct=True),
            completed_count=Count(
                'assigned_tasks',
                filter=Q(assigned_tasks__project__in=scoped_projects, assigned_tasks__status=Task.STATUS_COMPLETED),
                distinct=True,
            ),
            overdue_count=Count(
                'assigned_tasks',
                filter=Q(assigned_tasks__project__in=scoped_projects, assigned_tasks__due_date__lt=today)
                & ~Q(assigned_tasks__status=Task.STATUS_COMPLETED),
                distinct=True,
            ),
        )
        .order_by('-assigned_count', 'first_name', 'username')
    )

    workload_rows = []
    chart_labels, chart_completed, chart_pending, chart_overdue = [], [], [], []
    for m in members:
        pending = max(0, m.assigned_count - m.completed_count)
        pct = round((m.completed_count / m.assigned_count) * 100) if m.assigned_count else 0
        is_high_load = pending >= 4 or m.overdue_count >= 1
        name = m.get_full_name().strip() or m.username
        workload_rows.append({
            'user': m,
            'name': name,
            'assigned': m.assigned_count,
            'completed': m.completed_count,
            'pending': pending,
            'overdue': m.overdue_count,
            'completion_pct': pct,
            'is_high_load': is_high_load,
        })
        chart_labels.append(name)
        chart_completed.append(m.completed_count)
        chart_pending.append(max(0, pending - m.overdue_count))
        chart_overdue.append(m.overdue_count)

    chart_data = {
        'labels': chart_labels,
        'completed': chart_completed,
        'pending': chart_pending,
        'overdue': chart_overdue,
    }

    return render(request, 'projects/workload.html', {
        'page_title': 'Team Workload',
        'workload_rows': workload_rows,
        'accessible_projects': accessible_projects,
        'selected_project': selected_project,
        'chart_data': chart_data,
    })


@login_required
def reports_view(request):
    """Reports centre allowing authorized CSV & branded PDF exports."""
    accessible_projects = get_accessible_projects(request.user)
    accessible_tasks = Task.objects.filter(project__in=accessible_projects)
    today = timezone.localdate()

    summary = {
        'projects': accessible_projects.count(),
        'tasks': accessible_tasks.count(),
        'completed': accessible_tasks.filter(status=Task.STATUS_COMPLETED).count(),
        'pending': accessible_tasks.exclude(status=Task.STATUS_COMPLETED).count(),
        'overdue': accessible_tasks.exclude(status=Task.STATUS_COMPLETED).filter(due_date__lt=today).count(),
    }

    return render(request, 'projects/reports.html', {
        'page_title': 'Reports & Exports',
        'accessible_projects': accessible_projects,
        'summary': summary,
    })


@login_required
def export_report_view(request):
    """Generate and stream authorized CSV or PDF reports."""
    report_type = request.GET.get('type', 'tasks').strip()
    fmt = request.GET.get('format', 'csv').strip().lower()
    project_id = request.GET.get('project', '').strip()
    today = timezone.localdate()

    accessible_projects = get_accessible_projects(request.user)
    selected_project = None
    if project_id.isdigit():
        selected_project = accessible_projects.filter(pk=int(project_id)).first()
        if not selected_project:
            raise PermissionDenied('You do not have access to this project.')
        accessible_projects = Project.objects.filter(pk=selected_project.pk)

    scope_label = selected_project.name if selected_project else 'All Accessible Projects'
    date_tag = today.strftime('%Y%m%d')

    if report_type == 'projects':
        headers = ['Project', 'Owner', 'Status', 'Start Date', 'Due Date', 'Total Tasks', 'Completed', 'Progress %', 'Time Logged']
        rows = []
        for p in accessible_projects:
            rows.append([
                p.name,
                p.owner.get_full_name() or p.owner.username,
                p.get_status_display(),
                p.start_date.strftime('%Y-%m-%d'),
                p.due_date.strftime('%Y-%m-%d'),
                p.total_tasks_count,
                p.completed_tasks_count,
                f'{p.progress_percentage}%',
                p.total_time_display,
            ])
        if fmt == 'pdf':
            stats = [('Projects', len(rows)), ('Total Tasks', sum(r[5] for r in rows)), ('Completed', sum(r[6] for r in rows))]
            return build_pdf_report(f'taskflow_projects_{date_tag}.pdf', 'Project Summary Report', scope_label, stats, headers, rows, use_landscape=True)
        return csv_response(f'taskflow_projects_{date_tag}.csv', headers, rows)

    if report_type == 'workload':
        members = (
            User.objects.filter(
                Q(owned_projects__in=accessible_projects) | Q(member_projects__in=accessible_projects)
            )
            .distinct()
            .annotate(
                assigned_count=Count('assigned_tasks', filter=Q(assigned_tasks__project__in=accessible_projects), distinct=True),
                completed_count=Count(
                    'assigned_tasks',
                    filter=Q(assigned_tasks__project__in=accessible_projects, assigned_tasks__status=Task.STATUS_COMPLETED),
                    distinct=True,
                ),
                overdue_count=Count(
                    'assigned_tasks',
                    filter=Q(assigned_tasks__project__in=accessible_projects, assigned_tasks__due_date__lt=today)
                    & ~Q(assigned_tasks__status=Task.STATUS_COMPLETED),
                    distinct=True,
                ),
            )
            .order_by('-assigned_count', 'username')
        )
        headers = ['Member', 'Username', 'Assigned Tasks', 'Completed', 'Pending', 'Overdue', 'Completion %']
        rows = []
        for m in members:
            pending = max(0, m.assigned_count - m.completed_count)
            pct = round((m.completed_count / m.assigned_count) * 100) if m.assigned_count else 0
            rows.append([
                m.get_full_name() or m.username,
                m.username,
                m.assigned_count,
                m.completed_count,
                pending,
                m.overdue_count,
                f'{pct}%',
            ])
        if fmt == 'pdf':
            stats = [('Members', len(rows)), ('Total Assigned', sum(r[2] for r in rows)), ('Overdue Tasks', sum(r[5] for r in rows))]
            return build_pdf_report(f'taskflow_workload_{date_tag}.pdf', 'Team Workload Summary', scope_label, stats, headers, rows, use_landscape=True)
        return csv_response(f'taskflow_workload_{date_tag}.csv', headers, rows)

    # Task exports: tasks, completed, pending
    qs = Task.objects.filter(project__in=accessible_projects).select_related('project', 'assigned_to').prefetch_related('subtasks', 'time_entries')
    title = 'Task List Report'
    if report_type == 'completed':
        qs = qs.filter(status=Task.STATUS_COMPLETED)
        title = 'Completed Tasks Report'
    elif report_type == 'pending':
        qs = qs.exclude(status=Task.STATUS_COMPLETED)
        title = 'Pending Tasks Report'

    headers = ['Task Title', 'Project', 'Assigned To', 'Priority', 'Status', 'Due Date', 'Subtasks', 'Time Logged']
    rows = [
        [
            t.title,
            t.project.name,
            (t.assigned_to.get_full_name() or t.assigned_to.username) if t.assigned_to else 'Unassigned',
            t.get_priority_display(),
            t.get_status_display(),
            t.due_date.strftime('%Y-%m-%d'),
            f'{t.subtasks_completed}/{t.subtasks_total}' if t.subtasks_total else '-',
            t.total_time_display,
        ]
        for t in qs
    ]
    if fmt == 'pdf':
        done_c = sum(1 for t in qs if t.status == Task.STATUS_COMPLETED)
        overdue_c = sum(1 for t in qs if t.is_overdue)
        stats = [('Total Tasks', len(rows)), ('Completed', done_c), ('Overdue', overdue_c)]
        return build_pdf_report(f'taskflow_{report_type}_{date_tag}.pdf', title, scope_label, stats, headers, rows, use_landscape=True)
    return csv_response(f'taskflow_{report_type}_{date_tag}.csv', headers, rows)


@login_required
def notifications_view(request):
    """Notification centre displaying database-backed notifications."""
    filter_type = request.GET.get('filter', 'all')
    notifications = Notification.objects.filter(recipient=request.user).select_related(
        'related_project', 'related_task'
    )
    if filter_type == 'unread':
        notifications = notifications.filter(is_read=False)

    return render(request, 'projects/notifications.html', {
        'page_title': 'Notifications',
        'notifications': notifications,
        'filter_type': filter_type,
    })


@login_required
@require_POST
def notification_mark_read_view(request, pk):
    """Mark a single notification as read (recipient only)."""
    notification = get_object_or_404(Notification, pk=pk, recipient=request.user)
    notification.is_read = True
    notification.save(update_fields=['is_read'])
    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('projects:notifications')


@login_required
@require_POST
def notifications_mark_all_read_view(request):
    """Mark all unread notifications for the logged-in user as read."""
    count = Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    if count:
        messages.success(request, f'Marked {count} notification(s) as read.')
    else:
        messages.info(request, 'All notifications are already read.')
    return redirect('projects:notifications')


@login_required
def global_search_view(request):
    """Advanced global search across projects, tasks, and team members with combined filters."""
    query = request.GET.get('q', '').strip()
    project_filter = request.GET.get('project', '').strip()
    status_filter = request.GET.get('status', '').strip()
    priority_filter = request.GET.get('priority', '').strip()
    assignee_filter = request.GET.get('assigned_to', '').strip()
    due_date_filter = request.GET.get('due_date', '').strip()
    overdue_only = request.GET.get('overdue', '') == '1'

    accessible_projects = get_accessible_projects(request.user)
    collaborators = (
        User.objects.filter(
            Q(id=request.user.id)
            | Q(owned_projects__in=accessible_projects)
            | Q(member_projects__in=accessible_projects)
        )
        .select_related('profile')
        .distinct()
        .order_by('first_name', 'username')
    )

    matching_projects = accessible_projects
    if query:
        matching_projects = matching_projects.filter(Q(name__icontains=query) | Q(description__icontains=query))
    if project_filter.isdigit():
        matching_projects = matching_projects.filter(pk=int(project_filter))

    matching_tasks = Task.objects.filter(project__in=accessible_projects).select_related(
        'project', 'assigned_to', 'assigned_to__profile'
    )
    if query:
        matching_tasks = matching_tasks.filter(
            Q(title__icontains=query) | Q(description__icontains=query) | Q(project__name__icontains=query)
        )
    if project_filter.isdigit():
        matching_tasks = matching_tasks.filter(project_id=int(project_filter))
    if status_filter in dict(Task.STATUS_CHOICES):
        matching_tasks = matching_tasks.filter(status=status_filter)
    if priority_filter in dict(Task.PRIORITY_CHOICES):
        matching_tasks = matching_tasks.filter(priority=priority_filter)
    if assignee_filter.isdigit():
        matching_tasks = matching_tasks.filter(assigned_to_id=int(assignee_filter))
    if due_date_filter:
        matching_tasks = matching_tasks.filter(due_date=due_date_filter)
    if overdue_only:
        matching_tasks = matching_tasks.exclude(status=Task.STATUS_COMPLETED).filter(due_date__lt=timezone.localdate())

    matching_members = collaborators
    if query:
        matching_members = matching_members.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
        )

    has_filters = any([query, project_filter, status_filter, priority_filter, assignee_filter, due_date_filter, overdue_only])

    return render(request, 'projects/search_results.html', {
        'page_title': 'Search & Filter',
        'query': query,
        'matching_projects': matching_projects if has_filters else Project.objects.none(),
        'matching_tasks': matching_tasks if has_filters else Task.objects.none(),
        'matching_members': matching_members if query else User.objects.none(),
        'accessible_projects': accessible_projects,
        'collaborators': collaborators,
        'project_filter': project_filter,
        'status_filter': status_filter,
        'priority_filter': priority_filter,
        'assignee_filter': assignee_filter,
        'due_date_filter': due_date_filter,
        'overdue_only': overdue_only,
        'has_filters': has_filters,
        'status_choices': Task.STATUS_CHOICES,
        'priority_choices': Task.PRIORITY_CHOICES,
    })
