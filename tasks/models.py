"""
Models for tasks, subtasks, dependencies, recurring tasks, comments (with
replies & @mentions), time tracking entries, and secure file attachments.
"""

import os
from datetime import timedelta
from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class Task(models.Model):
    PRIORITY_HIGH = 'high'
    PRIORITY_MEDIUM = 'medium'
    PRIORITY_LOW = 'low'

    PRIORITY_CHOICES = [
        (PRIORITY_HIGH, 'High'),
        (PRIORITY_MEDIUM, 'Medium'),
        (PRIORITY_LOW, 'Low'),
    ]

    STATUS_TODO = 'todo'
    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_COMPLETED = 'completed'

    STATUS_CHOICES = [
        (STATUS_TODO, 'To Do'),
        (STATUS_IN_PROGRESS, 'In Progress'),
        (STATUS_COMPLETED, 'Completed'),
    ]

    RECURRENCE_NONE = 'none'
    RECURRENCE_DAILY = 'daily'
    RECURRENCE_WEEKLY = 'weekly'
    RECURRENCE_MONTHLY = 'monthly'

    RECURRENCE_CHOICES = [
        (RECURRENCE_NONE, 'None'),
        (RECURRENCE_DAILY, 'Daily'),
        (RECURRENCE_WEEKLY, 'Weekly'),
        (RECURRENCE_MONTHLY, 'Monthly'),
    ]

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    project = models.ForeignKey(
        'projects.Project',
        on_delete=models.CASCADE,
        related_name='tasks',
    )
    assigned_to = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_tasks',
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_tasks',
    )
    priority = models.CharField(
        max_length=10,
        choices=PRIORITY_CHOICES,
        default=PRIORITY_MEDIUM,
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_TODO,
    )
    start_date = models.DateField(null=True, blank=True)
    due_date = models.DateField()
    completed_at = models.DateTimeField(null=True, blank=True)

    # Task dependencies (prerequisite tasks that must finish before this task)
    dependencies = models.ManyToManyField(
        'self',
        symmetrical=False,
        blank=True,
        related_name='dependent_tasks',
    )

    # Recurring task settings
    recurrence = models.CharField(
        max_length=15,
        choices=RECURRENCE_CHOICES,
        default=RECURRENCE_NONE,
    )
    recurrence_parent = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='recurrence_instances',
    )
    next_recurrence_date = models.DateField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['due_date', '-created_at']

    def __str__(self):
        return f"{self.title} ({self.project.name})"

    def clean(self):
        super().clean()
        if self.assigned_to_id and self.project_id:
            if not self.project.is_accessible_by(self.assigned_to):
                raise ValidationError({
                    'assigned_to': 'The assigned user must be the owner or a member of the selected project.'
                })
        if self.start_date and self.due_date and self.start_date > self.due_date:
            raise ValidationError({
                'due_date': 'Due date cannot be before the start date.'
            })

    def save(self, *args, **kwargs):
        if self.status == self.STATUS_COMPLETED and not self.completed_at:
            self.completed_at = timezone.now()
        elif self.status != self.STATUS_COMPLETED and self.completed_at:
            self.completed_at = None

        if self.recurrence != self.RECURRENCE_NONE and not self.next_recurrence_date and self.due_date:
            self.next_recurrence_date = self.compute_next_date(self.due_date)
        elif self.recurrence == self.RECURRENCE_NONE:
            self.next_recurrence_date = None

        super().save(*args, **kwargs)

    def compute_next_date(self, base_date):
        """Calculate next recurrence date safely (daily, weekly, monthly)."""
        if self.recurrence == self.RECURRENCE_DAILY:
            return base_date + timedelta(days=1)
        if self.recurrence == self.RECURRENCE_WEEKLY:
            return base_date + timedelta(weeks=1)
        if self.recurrence == self.RECURRENCE_MONTHLY:
            # Move to same day next month, clamping to month's last day
            import calendar
            year = base_date.year + (1 if base_date.month == 12 else 0)
            month = 1 if base_date.month == 12 else base_date.month + 1
            last_day = calendar.monthrange(year, month)[1]
            return base_date.replace(year=year, month=month, day=min(base_date.day, last_day))
        return None

    def would_create_cycle(self, prerequisite_task):
        """
        Detect circular dependencies using BFS.
        Returns True if adding `prerequisite_task` as a dependency of `self`
        would create a cycle (including self-dependency).
        """
        if not self.pk or not prerequisite_task or not prerequisite_task.pk:
            return False
        if self.pk == prerequisite_task.pk:
            return True

        visited = set()
        queue = [prerequisite_task]
        while queue:
            current = queue.pop(0)
            if current.pk in visited:
                continue
            visited.add(current.pk)
            if current.pk == self.pk:
                return True
            for parent_dep in current.dependencies.all():
                if parent_dep.pk not in visited:
                    queue.append(parent_dep)
        return False

    @property
    def effective_start_date(self):
        if self.start_date:
            return self.start_date
        created_d = self.created_at.date() if self.created_at else self.due_date
        return min(created_d, self.due_date)

    @property
    def is_overdue(self):
        return self.status != self.STATUS_COMPLETED and self.due_date < timezone.localdate()

    @property
    def is_due_today(self):
        return self.due_date == timezone.localdate()

    @property
    def is_due_soon(self):
        today = timezone.localdate()
        return (
            self.status != self.STATUS_COMPLETED
            and today <= self.due_date <= today + timedelta(days=3)
        )

    @property
    def subtasks_total(self):
        return self.subtasks.count()

    @property
    def subtasks_completed(self):
        return self.subtasks.filter(is_completed=True).count()

    @property
    def subtask_progress(self):
        total = self.subtasks_total
        if total == 0:
            return 0
        return round((self.subtasks_completed / total) * 100)

    @property
    def incomplete_dependencies(self):
        return self.dependencies.exclude(status=self.STATUS_COMPLETED)

    @property
    def is_blocked(self):
        return self.status != self.STATUS_COMPLETED and self.incomplete_dependencies.exists()

    @property
    def total_time_seconds(self):
        total = 0
        now = timezone.now()
        for entry in self.time_entries.all():
            total += entry.effective_duration_seconds(now=now)
        return total

    @property
    def total_time_display(self):
        secs = self.total_time_seconds
        hours = secs // 3600
        minutes = (secs % 3600) // 60
        rem_secs = secs % 60
        if hours:
            return f"{hours}h {minutes:02d}m"
        return f"{minutes}m {rem_secs:02d}s"


class Subtask(models.Model):
    """Checklist item belonging to a parent Task."""
    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name='subtasks',
    )
    title = models.CharField(max_length=200)
    is_completed = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_subtasks',
    )
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['order', 'created_at']

    def __str__(self):
        mark = '✓' if self.is_completed else '○'
        return f"[{mark}] {self.title}"


class Comment(models.Model):
    """Task discussion comment supporting replies and @username mentions."""
    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name='comments',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='task_comments',
    )
    parent = models.ForeignKey(
        'self',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='replies',
    )
    content = models.TextField()
    is_edited = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"Comment by {self.user.username} on {self.task.title}"


class TimeEntry(models.Model):
    """Tracks time spent on a task via live timer or manual entry."""
    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name='time_entries',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='time_entries',
    )
    description = models.CharField(max_length=255, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)
    is_running = models.BooleanField(default=False)
    is_paused = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username} - {self.task.title} ({self.duration_display})"

    def effective_duration_seconds(self, now=None):
        total = self.duration_seconds
        if self.is_running and not self.is_paused and self.started_at:
            current = now or timezone.now()
            elapsed = max(0, int((current - self.started_at).total_seconds()))
            total += elapsed
        return total

    @property
    def duration_display(self):
        secs = self.effective_duration_seconds()
        hours = secs // 3600
        minutes = (secs % 3600) // 60
        rem_secs = secs % 60
        if hours:
            return f"{hours}h {minutes:02d}m {rem_secs:02d}s"
        return f"{minutes:02d}m {rem_secs:02d}s"


def validate_attachment_file(file_obj):
    """Validate uploaded attachment extension and file size."""
    ext = os.path.splitext(file_obj.name)[1].lower()
    allowed = getattr(
        settings,
        'TASK_ATTACHMENT_ALLOWED_EXTENSIONS',
        {'.pdf', '.docx', '.xlsx', '.png', '.jpg', '.jpeg'},
    )
    if ext not in allowed:
        raise ValidationError(
            f'Unsupported file type "{ext}". Allowed types: {", ".join(sorted(allowed))}.'
        )
    max_bytes = getattr(settings, 'TASK_ATTACHMENT_MAX_BYTES', 10 * 1024 * 1024)
    if file_obj.size > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ValidationError(f'File size exceeds the {max_mb} MB limit.')


class TaskAttachment(models.Model):
    """Private file attachment linked to a task (never publicly served)."""
    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name='attachments',
    )
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='uploaded_attachments',
    )
    file = models.FileField(
        upload_to='task_attachments/%Y/%m/',
        validators=[validate_attachment_file],
    )
    original_filename = models.CharField(max_length=255)
    file_size = models.PositiveIntegerField(default=0)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"{self.original_filename} ({self.task.title})"

    @property
    def extension(self):
        return os.path.splitext(self.original_filename)[1].lower().lstrip('.')

    @property
    def size_display(self):
        if self.file_size < 1024:
            return f"{self.file_size} B"
        if self.file_size < 1024 * 1024:
            return f"{self.file_size / 1024:.1f} KB"
        return f"{self.file_size / (1024 * 1024):.1f} MB"
