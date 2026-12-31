"""
Views for Kanban board, task list, task CRUD, subtasks, dependencies,
recurring tasks, discussions (replies & @mentions), time tracking,
secure file attachments, My Tasks, Calendar, and Gantt Timeline.
"""

import calendar
import json
from datetime import date, timedelta
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from projects.models import Notification, Project
from projects.utils import (
    create_notification,
    extract_and_notify_mentions,
    generate_due_recurring_tasks,
    get_accessible_projects,
    log_activity,
)
from .forms import (
    CommentForm,
    ManualTimeEntryForm,
    SubtaskForm,
    TaskAttachmentForm,
    TaskForm,
)
from .models import Comment, Subtask, Task, TaskAttachment, TimeEntry


def _get_accessible_task_or_403(pk, user):
    """Fetch a task and enforce that the user has access to its project."""
    task = get_object_or_404(
        Task.objects.select_related(
            'project', 'project__owner', 'assigned_to', 'assigned_to__profile', 'created_by'
        ).prefetch_related('subtasks', 'dependencies', 'dependent_tasks', 'time_entries', 'attachments'),
        pk=pk,
    )
    if not task.project.is_accessible_by(user):
        raise PermissionDenied('You do not have permission to access this task.')
    return task


def _can_modify_task(task, user):
    """Owner/Manager can modify any task; Team Member can modify assigned or created tasks."""
    if task.project.can_manage_project(user):
        return True
    return task.assigned_to_id == user.id or task.created_by_id == user.id


def _can_delete_task(task, user):
    """Owner, Manager, or creator can delete a task."""
    return task.project.can_manage_project(user) or task.created_by_id == user.id


@login_required
def task_board_view(request):
    """Kanban board displaying TO DO, IN PROGRESS, and COMPLETED columns."""
    accessible_projects = get_accessible_projects(request.user)
    generate_due_recurring_tasks(accessible_projects)
    tasks = (
        Task.objects.filter(project__in=accessible_projects)
        .select_related('project', 'assigned_to', 'assigned_to__profile')
        .prefetch_related('subtasks', 'dependencies')
    )

    project_id = request.GET.get('project', '').strip()
    priority_filter = request.GET.get('priority', '').strip()
    query = request.GET.get('q', '').strip()

    selected_project = None
    if project_id.isdigit():
        selected_project = accessible_projects.filter(pk=int(project_id)).first()
        if selected_project:
            tasks = tasks.filter(project=selected_project)
    if priority_filter in dict(Task.PRIORITY_CHOICES):
        tasks = tasks.filter(priority=priority_filter)
    if query:
        tasks = tasks.filter(Q(title__icontains=query) | Q(description__icontains=query))

    return render(request, 'tasks/task_board.html', {
        'page_title': 'Kanban Board',
        'accessible_projects': accessible_projects,
        'selected_project': selected_project,
        'priority_filter': priority_filter,
        'search_query': query,
        'todo_tasks': tasks.filter(status=Task.STATUS_TODO),
        'in_progress_tasks': tasks.filter(status=Task.STATUS_IN_PROGRESS),
        'completed_tasks': tasks.filter(status=Task.STATUS_COMPLETED),
        'priority_choices': Task.PRIORITY_CHOICES,
    })


@login_required
def task_list_view(request):
    """Paginated table-based task list with search, filters, and sorting."""
    accessible_projects = get_accessible_projects(request.user)
    tasks = (
        Task.objects.filter(project__in=accessible_projects)
        .select_related('project', 'assigned_to', 'assigned_to__profile')
        .prefetch_related('subtasks', 'dependencies')
    )

    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    priority_filter = request.GET.get('priority', '').strip()
    project_id = request.GET.get('project', '').strip()
    sort_by = request.GET.get('sort', 'deadline_asc').strip()

    if query:
        tasks = tasks.filter(
            Q(title__icontains=query)
            | Q(description__icontains=query)
            | Q(project__name__icontains=query)
        )
    if status_filter in dict(Task.STATUS_CHOICES):
        tasks = tasks.filter(status=status_filter)
    if priority_filter in dict(Task.PRIORITY_CHOICES):
        tasks = tasks.filter(priority=priority_filter)
    if project_id.isdigit():
        tasks = tasks.filter(project_id=int(project_id))

    sort_map = {
        'deadline_asc': 'due_date',
        'deadline_desc': '-due_date',
        'newest': '-created_at',
        'title': 'title',
    }
    tasks = tasks.order_by(sort_map.get(sort_by, 'due_date'))

    paginator = Paginator(tasks, 10)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'tasks/task_list.html', {
        'page_title': 'All Tasks',
        'page_obj': page_obj,
        'accessible_projects': accessible_projects,
        'search_query': query,
        'status_filter': status_filter,
        'priority_filter': priority_filter,
        'project_filter': project_id,
        'sort_by': sort_by,
        'status_choices': Task.STATUS_CHOICES,
        'priority_choices': Task.PRIORITY_CHOICES,
    })


@login_required
def task_create_view(request):
    """Create a new task inside an accessible project."""
    accessible_projects = get_accessible_projects(request.user)
    if not accessible_projects.exists():
        messages.warning(request, 'Create or join a project first before adding tasks.')
        return redirect('projects:project_create')

    selected_project = None
    project_param = request.GET.get('project', '').strip()
    if project_param.isdigit():
        selected_project = accessible_projects.filter(pk=int(project_param)).first()

    initial = {}
    if selected_project:
        initial['project'] = selected_project
    status_param = request.GET.get('status', '').strip()
    if status_param in dict(Task.STATUS_CHOICES):
        initial['status'] = status_param

    if request.method == 'POST':
        form = TaskForm(request.POST, user=request.user, selected_project=selected_project)
        if form.is_valid():
            task = form.save(commit=False)
            task.created_by = request.user
            # Team Members can only assign to themselves or leave unassigned unless Owner/Manager
            if not task.project.can_assign_tasks(request.user) and task.assigned_to and task.assigned_to_id != request.user.id:
                messages.error(request, 'Only Project Owners or Managers can assign tasks to other members.')
                return render(request, 'tasks/task_create.html', {
                    'page_title': 'Create Task',
                    'form': form,
                    'is_edit': False,
                    'next': request.POST.get('next', ''),
                })
            task.save()
            form.save_m2m()

            actor_name = request.user.get_full_name().strip() or request.user.username
            log_activity(
                user=request.user,
                action='task_created',
                description=f'{actor_name} created task "{task.title}".',
                project=task.project,
                task=task,
            )
            if task.assigned_to:
                create_notification(
                    recipient=task.assigned_to,
                    message=f'You have been assigned a new task: "{task.title}" in {task.project.name}.',
                    notification_type=Notification.TYPE_TASK_ASSIGNED,
                    related_project=task.project,
                    related_task=task,
                    actor=request.user,
                )

            messages.success(request, f'Task "{task.title}" created successfully!')
            next_url = request.POST.get('next')
            if next_url and next_url.startswith('/'):
                return redirect(next_url)
            return redirect('tasks:task_detail', pk=task.pk)
    else:
        form = TaskForm(user=request.user, selected_project=selected_project, initial=initial)

    return render(request, 'tasks/task_create.html', {
        'page_title': 'Create Task',
        'form': form,
        'is_edit': False,
        'next': request.GET.get('next', ''),
    })


@login_required
def task_edit_view(request, pk):
    """Edit an existing task with RBAC, membership, and cycle validation."""
    task = _get_accessible_task_or_403(pk, request.user)
    if not _can_modify_task(task, request.user):
        raise PermissionDenied('You do not have permission to edit this task.')

    old_assignee_id = task.assigned_to_id
    old_status = task.status

    if request.method == 'POST':
        form = TaskForm(request.POST, instance=task, user=request.user, selected_project=task.project)
        if form.is_valid():
            updated_task = form.save(commit=False)
            if not task.project.can_assign_tasks(request.user) and updated_task.assigned_to_id != old_assignee_id:
                messages.error(request, 'Only Project Owners or Managers can reassign tasks.')
                return render(request, 'tasks/task_create.html', {
                    'page_title': f'Edit Task: {task.title}',
                    'form': form,
                    'task': task,
                    'is_edit': True,
                })
            updated_task.save()
            form.save_m2m()
            actor_name = request.user.get_full_name().strip() or request.user.username

            if updated_task.status != old_status:
                log_activity(
                    user=request.user,
                    action='task_status_changed',
                    description=(
                        f'{actor_name} moved "{updated_task.title}" from '
                        f'{dict(Task.STATUS_CHOICES).get(old_status)} to {updated_task.get_status_display()}.'
                    ),
                    project=updated_task.project,
                    task=updated_task,
                )
            else:
                log_activity(
                    user=request.user,
                    action='task_updated',
                    description=f'{actor_name} updated task "{updated_task.title}".',
                    project=updated_task.project,
                    task=updated_task,
                )

            if updated_task.assigned_to and updated_task.assigned_to_id != old_assignee_id:
                create_notification(
                    recipient=updated_task.assigned_to,
                    message=f'You have been assigned to task "{updated_task.title}" in {updated_task.project.name}.',
                    notification_type=Notification.TYPE_TASK_ASSIGNED,
                    related_project=updated_task.project,
                    related_task=updated_task,
                    actor=request.user,
                )
            elif updated_task.assigned_to and updated_task.status != old_status:
                create_notification(
                    recipient=updated_task.assigned_to,
                    message=f'Task "{updated_task.title}" status changed to {updated_task.get_status_display()}.',
                    notification_type=Notification.TYPE_STATUS_CHANGED,
                    related_project=updated_task.project,
                    related_task=updated_task,
                    actor=request.user,
                )

            messages.success(request, f'Task "{updated_task.title}" updated successfully.')
            return redirect('tasks:task_detail', pk=updated_task.pk)
    else:
        form = TaskForm(instance=task, user=request.user, selected_project=task.project)

    return render(request, 'tasks/task_create.html', {
        'page_title': f'Edit Task: {task.title}',
        'form': form,
        'task': task,
        'is_edit': True,
    })


@login_required
@require_POST
def task_delete_view(request, pk):
    """Delete a task (Project Owner, Project Manager, or task creator)."""
    task = _get_accessible_task_or_403(pk, request.user)
    if not _can_delete_task(task, request.user):
        raise PermissionDenied('Only the project owner, manager, or task creator can delete this task.')

    project = task.project
    title = task.title
    actor_name = request.user.get_full_name().strip() or request.user.username
    task.delete()

    log_activity(
        user=request.user,
        action='task_deleted',
        description=f'{actor_name} deleted task "{title}".',
        project=project,
    )
    messages.success(request, f'Task "{title}" has been deleted.')

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('projects:project_detail', pk=project.pk)


@login_required
def task_detail_view(request, pk):
    """
    Rich Task Workspace: details, subtasks checklist, dependencies, recurring
    settings, threaded discussions with @mentions, time tracking, and private
    file attachments.
    """
    task = _get_accessible_task_or_403(pk, request.user)

    if request.method == 'POST':
        comment_form = CommentForm(request.POST)
        if comment_form.is_valid():
            comment = comment_form.save(commit=False)
            comment.task = task
            comment.user = request.user
            parent_id = request.POST.get('parent_id', '').strip()
            if parent_id.isdigit():
                parent_comment = Comment.objects.filter(pk=int(parent_id), task=task).first()
                if parent_comment:
                    comment.parent = parent_comment
            comment.save()

            actor_name = request.user.get_full_name().strip() or request.user.username
            log_activity(
                user=request.user,
                action='comment_added',
                description=f'{actor_name} commented on "{task.title}".',
                project=task.project,
                task=task,
            )

            mentioned_users = extract_and_notify_mentions(comment.content, task, request.user)
            mentioned_ids = {u.id for u in mentioned_users}

            recipients = {task.project.owner}
            if task.assigned_to:
                recipients.add(task.assigned_to)
            if comment.parent and comment.parent.user:
                recipients.add(comment.parent.user)
            for recipient in recipients:
                if recipient.id not in mentioned_ids:
                    create_notification(
                        recipient=recipient,
                        message=f'{actor_name} commented on task "{task.title}".',
                        notification_type=Notification.TYPE_COMMENT,
                        related_project=task.project,
                        related_task=task,
                        actor=request.user,
                    )

            messages.success(request, 'Comment posted.')
            return redirect('tasks:task_detail', pk=task.pk)
    else:
        comment_form = CommentForm()

    top_comments = (
        task.comments.filter(parent__isnull=True)
        .select_related('user', 'user__profile')
        .prefetch_related('replies', 'replies__user', 'replies__user__profile')
    )
    activities = task.activities.select_related('user', 'user__profile')[:15]
    subtasks = task.subtasks.all()
    available_dependencies = task.project.tasks.exclude(pk=task.pk).exclude(
        pk__in=task.dependencies.values_list('pk', flat=True)
    )
    time_entries = task.time_entries.select_related('user', 'user__profile')[:20]
    active_timer_on_task = TimeEntry.objects.filter(
        task=task, user=request.user, is_running=True
    ).first()
    other_active_timer = TimeEntry.objects.filter(
        user=request.user, is_running=True
    ).exclude(task=task).select_related('task').first()
    attachments = task.attachments.select_related('uploaded_by')
    team_usernames = [u.username for u in task.project.get_team_users()]

    return render(request, 'tasks/task_detail.html', {
        'page_title': task.title,
        'task': task,
        'subtasks': subtasks,
        'subtask_form': SubtaskForm(),
        'comments': top_comments,
        'comment_form': comment_form,
        'comment_count': task.comments.count(),
        'activities': activities,
        'dependencies': task.dependencies.select_related('assigned_to'),
        'incomplete_dependencies': task.incomplete_dependencies,
        'dependent_tasks': task.dependent_tasks.all(),
        'available_dependencies': available_dependencies,
        'time_entries': time_entries,
        'manual_time_form': ManualTimeEntryForm(),
        'active_timer_on_task': active_timer_on_task,
        'other_active_timer': other_active_timer,
        'attachments': attachments,
        'attachment_form': TaskAttachmentForm(),
        'can_edit': _can_modify_task(task, request.user),
        'can_delete': _can_delete_task(task, request.user),
        'can_manage_project': task.project.can_manage_project(request.user),
        'status_choices': Task.STATUS_CHOICES,
        'team_usernames': team_usernames,
    })


# ---------- Subtasks CRUD ----------
@login_required
@require_POST
def subtask_create_view(request, task_pk):
    task = _get_accessible_task_or_403(task_pk, request.user)
    form = SubtaskForm(request.POST)
    if form.is_valid():
        sub = form.save(commit=False)
        sub.task = task
        sub.created_by = request.user
        sub.order = task.subtasks.count()
        sub.save()
        log_activity(
            user=request.user,
            action='subtask_created',
            description=f'Added subtask "{sub.title}" to "{task.title}".',
            project=task.project,
            task=task,
        )
        messages.success(request, 'Subtask added.')
    else:
        messages.error(request, 'Please enter a valid subtask title.')
    return redirect('tasks:task_detail', pk=task.pk)


@login_required
@require_POST
def subtask_toggle_view(request, pk):
    subtask = get_object_or_404(Subtask.objects.select_related('task', 'task__project'), pk=pk)
    task = subtask.task
    if not task.project.is_accessible_by(request.user):
        raise PermissionDenied('You do not have permission to access this subtask.')

    subtask.is_completed = not subtask.is_completed
    subtask.save(update_fields=['is_completed', 'updated_at'])

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            'ok': True,
            'is_completed': subtask.is_completed,
            'completed': task.subtasks_completed,
            'total': task.subtasks_total,
            'progress': task.subtask_progress,
        })
    return redirect('tasks:task_detail', pk=task.pk)


@login_required
@require_POST
def subtask_edit_view(request, pk):
    subtask = get_object_or_404(Subtask.objects.select_related('task', 'task__project'), pk=pk)
    task = subtask.task
    if not task.project.is_accessible_by(request.user):
        raise PermissionDenied('You do not have permission to edit this subtask.')
    new_title = request.POST.get('title', '').strip()
    if new_title:
        subtask.title = new_title[:200]
        subtask.save(update_fields=['title', 'updated_at'])
        messages.success(request, 'Subtask updated.')
    else:
        messages.error(request, 'Subtask title cannot be empty.')
    return redirect('tasks:task_detail', pk=task.pk)


@login_required
@require_POST
def subtask_delete_view(request, pk):
    subtask = get_object_or_404(Subtask.objects.select_related('task', 'task__project'), pk=pk)
    task = subtask.task
    if not task.project.is_accessible_by(request.user):
        raise PermissionDenied('You do not have permission to delete this subtask.')
    subtask.delete()
    messages.info(request, 'Subtask removed.')
    return redirect('tasks:task_detail', pk=task.pk)


# ---------- Task Dependencies ----------
@login_required
@require_POST
def dependency_add_view(request, task_pk):
    task = _get_accessible_task_or_403(task_pk, request.user)
    if not _can_modify_task(task, request.user):
        raise PermissionDenied('You do not have permission to modify dependencies on this task.')

    prereq_id = request.POST.get('prerequisite_id', '').strip()
    if not prereq_id.isdigit():
        messages.error(request, 'Please select a valid prerequisite task.')
        return redirect('tasks:task_detail', pk=task.pk)

    prereq = get_object_or_404(Task, pk=int(prereq_id), project=task.project)
    if task.would_create_cycle(prereq):
        messages.error(request, f'Circular dependency rejected: "{prereq.title}" cannot be a prerequisite of "{task.title}".')
        return redirect('tasks:task_detail', pk=task.pk)

    task.dependencies.add(prereq)
    log_activity(
        user=request.user,
        action='dependency_added',
        description=f'Marked "{task.title}" as depending on "{prereq.title}".',
        project=task.project,
        task=task,
    )
    messages.success(request, f'Added prerequisite: "{prereq.title}".')
    return redirect('tasks:task_detail', pk=task.pk)


@login_required
@require_POST
def dependency_remove_view(request, task_pk, prereq_pk):
    task = _get_accessible_task_or_403(task_pk, request.user)
    if not _can_modify_task(task, request.user):
        raise PermissionDenied('You do not have permission to modify dependencies on this task.')
    prereq = get_object_or_404(Task, pk=prereq_pk, project=task.project)
    task.dependencies.remove(prereq)
    messages.info(request, f'Removed prerequisite: "{prereq.title}".')
    return redirect('tasks:task_detail', pk=task.pk)


# ---------- Comments Edit / Delete ----------
@login_required
@require_POST
def comment_edit_view(request, pk):
    """Allow only the comment author to edit their comment."""
    comment = get_object_or_404(Comment.objects.select_related('task', 'task__project'), pk=pk)
    if not comment.task.project.is_accessible_by(request.user):
        raise PermissionDenied('You do not have permission to access this task.')
    if comment.user_id != request.user.id:
        raise PermissionDenied('You can only edit your own comments.')

    content = request.POST.get('content', '').strip()
    if content:
        comment.content = content
        comment.is_edited = True
        comment.save(update_fields=['content', 'is_edited', 'updated_at'])
        extract_and_notify_mentions(content, comment.task, request.user)
        messages.success(request, 'Comment updated.')
    else:
        messages.error(request, 'Comment cannot be empty.')
    return redirect('tasks:task_detail', pk=comment.task.pk)


@login_required
@require_POST
def comment_delete_view(request, pk):
    """Allow comment author, Project Owner, or Project Manager to delete a comment."""
    comment = get_object_or_404(Comment.objects.select_related('task', 'task__project'), pk=pk)
    task = comment.task
    if not task.project.is_accessible_by(request.user):
        raise PermissionDenied('You do not have permission to access this task.')
    if comment.user_id != request.user.id and not task.project.can_manage_project(request.user):
        raise PermissionDenied('You can only delete your own comments.')
    comment.delete()
    messages.info(request, 'Comment removed.')
    return redirect('tasks:task_detail', pk=task.pk)


# ---------- Status Updates ----------
@login_required
@require_POST
def task_update_status_view(request, pk):
    """Update task status (standard HTML form or AJAX Kanban drag-and-drop)."""
    task = _get_accessible_task_or_403(pk, request.user)
    new_status = request.POST.get('status', '').strip()
    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'

    if new_status not in dict(Task.STATUS_CHOICES):
        if is_ajax:
            return JsonResponse({'ok': False, 'error': 'Invalid status value.'}, status=400)
        messages.error(request, 'Invalid task status selected.')
        return redirect('tasks:task_detail', pk=task.pk)

    if new_status != task.status:
        # Warn (don't block) if user completes a task with incomplete prerequisites
        if new_status == Task.STATUS_COMPLETED and task.incomplete_dependencies.exists():
            prereq_names = ', '.join(t.title for t in task.incomplete_dependencies[:3])
            if not is_ajax:
                messages.warning(
                    request,
                    f'Heads up: prerequisite task(s) are still incomplete ({prereq_names}).',
                )

        old_display = task.get_status_display()
        task.status = new_status
        task.save()  # Triggers completed_at bookkeeping

        actor_name = request.user.get_full_name().strip() or request.user.username
        log_activity(
            user=request.user,
            action='task_status_changed',
            description=f'{actor_name} changed "{task.title}" from {old_display} to {task.get_status_display()}.',
            project=task.project,
            task=task,
        )

        recipients = {task.project.owner}
        if task.assigned_to:
            recipients.add(task.assigned_to)
        for recipient in recipients:
            create_notification(
                recipient=recipient,
                message=f'Task "{task.title}" moved to {task.get_status_display()}.',
                notification_type=Notification.TYPE_STATUS_CHANGED,
                related_project=task.project,
                related_task=task,
                actor=request.user,
            )

    if is_ajax:
        return JsonResponse({
            'ok': True,
            'task_id': task.pk,
            'status': task.status,
            'status_display': task.get_status_display(),
            'project_progress': task.project.progress_percentage,
        })

    messages.success(request, f'Task "{task.title}" marked as {task.get_status_display()}.')
    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('tasks:task_detail', pk=task.pk)


# ---------- Time Tracking ----------
@login_required
@require_POST
def timer_action_view(request, task_pk):
    """Start, pause, resume, or stop a task timer (prevents overlapping sessions per user)."""
    task = _get_accessible_task_or_403(task_pk, request.user)
    action = request.POST.get('action', '').strip()
    now = timezone.now()

    active = TimeEntry.objects.filter(user=request.user, is_running=True).select_related('task').first()

    if action == 'start':
        if active and active.task_id != task.pk:
            messages.error(
                request,
                f'You already have an active timer on "{active.task.title}". Stop it before starting another.',
            )
            return redirect('tasks:task_detail', pk=task.pk)
        if active and active.task_id == task.pk:
            if active.is_paused:
                active.is_paused = False
                active.started_at = now
                active.save(update_fields=['is_paused', 'started_at'])
                messages.info(request, 'Timer resumed.')
            return redirect('tasks:task_detail', pk=task.pk)

        TimeEntry.objects.create(
            task=task,
            user=request.user,
            description=request.POST.get('description', '').strip()[:255] or 'Work session',
            started_at=now,
            is_running=True,
            is_paused=False,
        )
        messages.success(request, f'Timer started for "{task.title}".')

    elif action == 'pause':
        if active and active.task_id == task.pk and not active.is_paused:
            elapsed = max(0, int((now - active.started_at).total_seconds())) if active.started_at else 0
            active.duration_seconds += elapsed
            active.is_paused = True
            active.started_at = None
            active.save(update_fields=['duration_seconds', 'is_paused', 'started_at'])
            messages.info(request, 'Timer paused.')

    elif action == 'stop':
        if active and active.task_id == task.pk:
            if not active.is_paused and active.started_at:
                elapsed = max(0, int((now - active.started_at).total_seconds()))
                active.duration_seconds += elapsed
            active.is_running = False
            active.is_paused = False
            active.started_at = None
            active.ended_at = now
            active.save()
            log_activity(
                user=request.user,
                action='time_logged',
                description=f'Logged {active.duration_display} on "{task.title}".',
                project=task.project,
                task=task,
            )
            messages.success(request, f'Timer stopped and saved ({active.duration_display}).')

    return redirect('tasks:task_detail', pk=task.pk)


@login_required
@require_POST
def time_entry_manual_view(request, task_pk):
    """Add a manual time entry to a task."""
    task = _get_accessible_task_or_403(task_pk, request.user)
    form = ManualTimeEntryForm(request.POST)
    if form.is_valid():
        entry = TimeEntry.objects.create(
            task=task,
            user=request.user,
            description=form.cleaned_data['description'] or 'Manual time log',
            duration_seconds=form.cleaned_data['total_seconds'],
            is_running=False,
            is_paused=False,
            ended_at=timezone.now(),
        )
        log_activity(
            user=request.user,
            action='time_logged',
            description=f'Logged {entry.duration_display} manually on "{task.title}".',
            project=task.project,
            task=task,
        )
        messages.success(request, f'Logged {entry.duration_display}.')
    else:
        messages.error(request, 'Enter a valid duration (at least 1 minute).')
    return redirect('tasks:task_detail', pk=task.pk)


@login_required
@require_POST
def time_entry_delete_view(request, pk):
    entry = get_object_or_404(TimeEntry.objects.select_related('task', 'task__project'), pk=pk)
    if not entry.task.project.is_accessible_by(request.user):
        raise PermissionDenied('Access denied.')
    if entry.user_id != request.user.id and not entry.task.project.can_manage_project(request.user):
        raise PermissionDenied('You can only delete your own time entries.')
    task_pk = entry.task.pk
    entry.delete()
    messages.info(request, 'Time entry removed.')
    return redirect('tasks:task_detail', pk=task_pk)


# ---------- Secure Private File Attachments ----------
@login_required
@require_POST
def attachment_upload_view(request, task_pk):
    """Upload a validated file attachment linked to a task."""
    task = _get_accessible_task_or_403(task_pk, request.user)
    form = TaskAttachmentForm(request.POST, request.FILES)
    if form.is_valid():
        uploaded_file = form.cleaned_data['file']
        used = sum(a.file_size or 0 for a in request.user.uploaded_attachments.all())
        if used + uploaded_file.size > settings.USER_UPLOAD_QUOTA_BYTES:
            messages.error(request, 'You have reached your 50 MB upload limit.')
            return redirect('tasks:task_detail', pk=task.pk)
        attachment = form.save(commit=False)
        attachment.task = task
        attachment.uploaded_by = request.user
        attachment.original_filename = uploaded_file.name[:255]
        attachment.file_size = uploaded_file.size
        attachment.save()
        log_activity(
            user=request.user,
            action='attachment_uploaded',
            description=f'Attached file "{attachment.original_filename}" to "{task.title}".',
            project=task.project,
            task=task,
        )
        messages.success(request, f'Attached "{attachment.original_filename}".')
    else:
        error_msg = '; '.join(
            str(e) for errs in form.errors.values() for e in errs
        ) or 'Invalid attachment.'
        messages.error(request, error_msg)
    return redirect('tasks:task_detail', pk=task.pk)


@login_required
def attachment_download_view(request, pk):
    """Download a private attachment ONLY after verifying project membership."""
    attachment = get_object_or_404(TaskAttachment.objects.select_related('task', 'task__project'), pk=pk)
    if not attachment.task.project.is_accessible_by(request.user):
        raise PermissionDenied('You do not have permission to download this file.')
    try:
        file_handle = attachment.file.open('rb')
    except FileNotFoundError:
        raise Http404('Attachment file not found on disk.')
    return FileResponse(file_handle, as_attachment=True, filename=attachment.original_filename)


@login_required
@require_POST
def attachment_delete_view(request, pk):
    attachment = get_object_or_404(TaskAttachment.objects.select_related('task', 'task__project'), pk=pk)
    task = attachment.task
    if not task.project.is_accessible_by(request.user):
        raise PermissionDenied('Access denied.')
    if attachment.uploaded_by_id != request.user.id and not task.project.can_manage_project(request.user):
        raise PermissionDenied('Only the uploader, manager, or owner can delete this attachment.')
    attachment.file.delete(save=False)
    attachment.delete()
    messages.info(request, 'Attachment deleted.')
    return redirect('tasks:task_detail', pk=task.pk)


# ---------- My Tasks, Calendar, and Gantt Timeline ----------
@login_required
def my_tasks_view(request):
    """Display only tasks assigned to the logged-in user with smart deadline sections."""
    accessible_projects = get_accessible_projects(request.user)
    today = timezone.localdate()
    base_qs = Task.objects.filter(
        project__in=accessible_projects,
        assigned_to=request.user,
    ).select_related('project').prefetch_related('subtasks', 'dependencies')

    tab = request.GET.get('tab', 'all')
    if tab not in ('all', 'today', 'upcoming', 'overdue', 'completed'):
        tab = 'all'

    counts = {
        'all': base_qs.count(),
        'today': base_qs.filter(due_date=today).exclude(status=Task.STATUS_COMPLETED).count(),
        'upcoming': base_qs.filter(due_date__gt=today).exclude(status=Task.STATUS_COMPLETED).count(),
        'overdue': base_qs.filter(due_date__lt=today).exclude(status=Task.STATUS_COMPLETED).count(),
        'completed': base_qs.filter(status=Task.STATUS_COMPLETED).count(),
    }

    if tab == 'today':
        tasks = base_qs.filter(due_date=today).exclude(status=Task.STATUS_COMPLETED)
    elif tab == 'upcoming':
        tasks = base_qs.filter(due_date__gt=today).exclude(status=Task.STATUS_COMPLETED)
    elif tab == 'overdue':
        tasks = base_qs.filter(due_date__lt=today).exclude(status=Task.STATUS_COMPLETED)
    elif tab == 'completed':
        tasks = base_qs.filter(status=Task.STATUS_COMPLETED)
    else:
        tasks = base_qs

    return render(request, 'tasks/my_tasks.html', {
        'page_title': 'My Tasks',
        'tasks': tasks.order_by('due_date', 'priority'),
        'active_tab': tab,
        'counts': counts,
        'status_choices': Task.STATUS_CHOICES,
        'today': today,
    })


@login_required
def calendar_view(request):
    """Monthly calendar displaying real database task deadlines."""
    today = timezone.localdate()
    try:
        year = int(request.GET.get('year', today.year))
        month = int(request.GET.get('month', today.month))
        if month < 1 or month > 12 or year < 2000 or year > 2100:
            raise ValueError
    except (ValueError, TypeError):
        year, month = today.year, today.month

    accessible_projects = get_accessible_projects(request.user)
    month_tasks = (
        Task.objects.filter(
            project__in=accessible_projects,
            due_date__year=year,
            due_date__month=month,
        )
        .select_related('project', 'assigned_to')
        .order_by('due_date', 'priority')
    )

    tasks_by_day = {}
    for task in month_tasks:
        tasks_by_day.setdefault(task.due_date.day, []).append(task)

    cal = calendar.Calendar(firstweekday=6)
    weeks = []
    for week in cal.monthdatescalendar(year, month):
        week_cells = []
        for day_date in week:
            in_month = day_date.month == month
            week_cells.append({
                'date': day_date,
                'day': day_date.day,
                'in_month': in_month,
                'is_today': day_date == today,
                'tasks': tasks_by_day.get(day_date.day, []) if in_month else [],
            })
        weeks.append(week_cells)

    prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
    next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)

    return render(request, 'tasks/calendar.html', {
        'page_title': 'Calendar',
        'month_name': calendar.month_name[month],
        'year': year,
        'month': month,
        'weeks': weeks,
        'prev_year': prev_year,
        'prev_month': prev_month,
        'next_year': next_year,
        'next_month': next_month,
        'month_task_count': month_tasks.count(),
        'today': today,
    })


@login_required
def timeline_view(request):
    """Interactive Gantt-style horizontal timeline displaying real task dates & dependencies."""
    today = timezone.localdate()
    accessible_projects = get_accessible_projects(request.user)

    # Window start defaults to 7 days before today (28-day window)
    start_param = request.GET.get('start', '').strip()
    try:
        window_start = date.fromisoformat(start_param) if start_param else today - timedelta(days=7)
    except ValueError:
        window_start = today - timedelta(days=7)

    window_days = 28
    window_end = window_start + timedelta(days=window_days - 1)
    days_list = [window_start + timedelta(days=i) for i in range(window_days)]

    project_id = request.GET.get('project', '').strip()
    selected_project = None
    tasks = (
        Task.objects.filter(project__in=accessible_projects)
        .select_related('project', 'assigned_to')
        .prefetch_related('subtasks', 'dependencies')
        .order_by('project__name', 'due_date')
    )
    if project_id.isdigit():
        selected_project = accessible_projects.filter(pk=int(project_id)).first()
        if selected_project:
            tasks = tasks.filter(project=selected_project)

    bars = []
    for task in tasks:
        t_start = task.effective_start_date
        t_end = task.due_date
        # Skip tasks entirely outside current window? Keep them in list or filter cleanly
        if t_end < window_start or t_start > window_end:
            continue
        clamped_start = max(t_start, window_start)
        clamped_end = min(t_end, window_end)
        offset_days = (clamped_start - window_start).days
        span_days = max(1, (clamped_end - clamped_start).days + 1)

        progress = 100 if task.status == Task.STATUS_COMPLETED else (
            task.subtask_progress if task.subtasks_total else (50 if task.status == Task.STATUS_IN_PROGRESS else 8)
        )
        bars.append({
            'task': task,
            'start_date': t_start,
            'due_date': t_end,
            'left_pct': round((offset_days / window_days) * 100, 2),
            'width_pct': round((span_days / window_days) * 100, 2),
            'progress': progress,
            'dep_titles': [d.title for d in task.dependencies.all()],
            'is_blocked': task.is_blocked,
        })

    today_offset = (today - window_start).days
    today_pct = round((today_offset / window_days) * 100, 2) if 0 <= today_offset < window_days else None

    return render(request, 'tasks/timeline.html', {
        'page_title': 'Timeline / Gantt',
        'accessible_projects': accessible_projects,
        'selected_project': selected_project,
        'window_start': window_start,
        'window_end': window_end,
        'prev_start': (window_start - timedelta(days=14)).isoformat(),
        'next_start': (window_start + timedelta(days=14)).isoformat(),
        'days_list': days_list,
        'today': today,
        'today_pct': today_pct,
        'bars': bars,
    })


@login_required
def project_members_api_view(request, project_id):
    """Return authorized project members and tasks as JSON for dynamic Task form dropdowns."""
    project = get_object_or_404(Project, pk=project_id)
    if not project.is_accessible_by(request.user):
        return JsonResponse({'error': 'Forbidden'}, status=403)

    members = [
        {
            'id': member.id,
            'name': member.get_full_name().strip() or member.username,
            'username': member.username,
        }
        for member in project.get_team_users()
    ]
    tasks = [
        {'id': t.id, 'title': t.title}
        for t in project.tasks.all().order_by('title')
    ]
    return JsonResponse({'members': members, 'tasks': tasks})
