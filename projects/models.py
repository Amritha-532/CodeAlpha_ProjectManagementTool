"""
Models for projects, role-based memberships, templates, activity logs,
and notifications in TaskFlow.
"""

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Project(models.Model):
    STATUS_PLANNED = 'planned'
    STATUS_ACTIVE = 'active'
    STATUS_ON_HOLD = 'on_hold'
    STATUS_COMPLETED = 'completed'

    STATUS_CHOICES = [
        (STATUS_PLANNED, 'Planned'),
        (STATUS_ACTIVE, 'Active'),
        (STATUS_ON_HOLD, 'On Hold'),
        (STATUS_COMPLETED, 'Completed'),
    ]

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    owner = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='owned_projects',
    )
    members = models.ManyToManyField(
        User,
        blank=True,
        related_name='member_projects',
    )
    start_date = models.DateField(default=timezone.localdate)
    due_date = models.DateField()
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_ACTIVE,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['due_date', '-created_at']

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.start_date and self.due_date and self.due_date < self.start_date:
            raise ValidationError({'due_date': 'Due date cannot be before the start date.'})

    def get_user_role(self, user):
        """
        Return the project-level role for `user`:
        'owner', 'manager', 'member', or None if not authorized.
        """
        if not user or not user.is_authenticated:
            return None
        if self.owner_id == user.id:
            return ProjectMembership.ROLE_OWNER
        membership = self.memberships.filter(user_id=user.id).first()
        if membership:
            return membership.role
        # Preserve backwards compatibility with legacy M2M records
        if self.members.filter(id=user.id).exists():
            return ProjectMembership.ROLE_MEMBER
        return None

    def is_accessible_by(self, user):
        """Return True if the user owns the project or is a member."""
        return self.get_user_role(user) is not None

    def can_manage_project(self, user):
        """Owner or Project Manager can update project info and manage all tasks."""
        return self.get_user_role(user) in (
            ProjectMembership.ROLE_OWNER,
            ProjectMembership.ROLE_MANAGER,
        )

    def can_manage_members(self, user):
        """Only the Project Owner can add/remove members, assign roles, or delete the project."""
        return self.get_user_role(user) == ProjectMembership.ROLE_OWNER

    def can_assign_tasks(self, user):
        """Owner and Project Manager can assign tasks to any project member."""
        return self.can_manage_project(user)

    def get_team_users(self):
        """Return all users participating in this project (owner + members)."""
        return (
            User.objects.filter(Q(id=self.owner_id) | Q(member_projects=self))
            .select_related('profile')
            .distinct()
            .order_by('first_name', 'username')
        )

    @property
    def total_tasks_count(self):
        return self.tasks.count()

    @property
    def completed_tasks_count(self):
        return self.tasks.filter(status='completed').count()

    @property
    def pending_tasks_count(self):
        return self.tasks.exclude(status='completed').count()

    @property
    def overdue_tasks_count(self):
        today = timezone.localdate()
        return self.tasks.exclude(status='completed').filter(due_date__lt=today).count()

    @property
    def progress_percentage(self):
        total = self.tasks.count()
        if total == 0:
            return 0
        completed = self.tasks.filter(status='completed').count()
        return round((completed / total) * 100)

    @property
    def total_time_seconds(self):
        total = 0
        for entry in self.tasks.prefetch_related('time_entries'):
            total += entry.total_time_seconds
        return total

    @property
    def total_time_display(self):
        secs = self.total_time_seconds
        hours = secs // 3600
        minutes = (secs % 3600) // 60
        return f"{hours}h {minutes:02d}m"

    @property
    def is_overdue(self):
        return self.status != self.STATUS_COMPLETED and self.due_date < timezone.localdate()


class ProjectMembership(models.Model):
    """Stores explicit project-level roles (Owner, Manager, Member)."""
    ROLE_OWNER = 'owner'
    ROLE_MANAGER = 'manager'
    ROLE_MEMBER = 'member'

    ROLE_CHOICES = [
        (ROLE_OWNER, 'Project Owner'),
        (ROLE_MANAGER, 'Project Manager'),
        (ROLE_MEMBER, 'Team Member'),
    ]

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='memberships',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='project_memberships',
    )
    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES,
        default=ROLE_MEMBER,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('project', 'user')
        ordering = ['role', 'user__first_name', 'user__username']

    def __str__(self):
        return f"{self.user.username} ({self.get_role_display()}) in {self.project.name}"


class ProjectTemplate(models.Model):
    """Reusable project template containing predefined tasks and subtasks."""
    name = models.CharField(max_length=150, unique=True)
    category = models.CharField(max_length=60, default='General')
    description = models.TextField()
    icon = models.CharField(max_length=50, default='bi-kanban')
    default_duration_days = models.PositiveIntegerField(default=30)
    suggested_tasks = models.JSONField(
        default=list,
        help_text='List of dicts: {title, description, priority, start_offset, due_offset, subtasks: []}',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class ActivityLog(models.Model):
    ACTION_CHOICES = [
        ('project_created', 'Project Created'),
        ('project_updated', 'Project Updated'),
        ('member_added', 'Member Added'),
        ('member_removed', 'Member Removed'),
        ('role_updated', 'Role Updated'),
        ('task_created', 'Task Created'),
        ('task_updated', 'Task Updated'),
        ('task_status_changed', 'Task Status Changed'),
        ('task_assigned', 'Task Assigned'),
        ('task_deleted', 'Task Deleted'),
        ('subtask_created', 'Subtask Created'),
        ('subtask_updated', 'Subtask Updated'),
        ('dependency_added', 'Dependency Added'),
        ('comment_added', 'Comment Added'),
        ('attachment_uploaded', 'Attachment Uploaded'),
        ('time_logged', 'Time Logged'),
        ('recurring_generated', 'Recurring Task Generated'),
        ('template_used', 'Project Created from Template'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='activity_logs',
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='activities',
    )
    task = models.ForeignKey(
        'tasks.Task',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='activities',
    )
    action = models.CharField(max_length=40, choices=ACTION_CHOICES)
    description = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.get_action_display()}: {self.description[:50]}"


class Notification(models.Model):
    TYPE_TASK_ASSIGNED = 'task_assigned'
    TYPE_DEADLINE = 'deadline_approaching'
    TYPE_OVERDUE = 'task_overdue'
    TYPE_COMMENT = 'comment_added'
    TYPE_MENTION = 'mention'
    TYPE_PROJECT_UPDATED = 'project_updated'
    TYPE_MEMBER_ADDED = 'member_added'
    TYPE_STATUS_CHANGED = 'status_changed'

    TYPE_CHOICES = [
        (TYPE_TASK_ASSIGNED, 'Task Assigned'),
        (TYPE_DEADLINE, 'Deadline Approaching'),
        (TYPE_OVERDUE, 'Task Overdue'),
        (TYPE_COMMENT, 'New Comment'),
        (TYPE_MENTION, 'Mentioned in Comment'),
        (TYPE_PROJECT_UPDATED, 'Project Updated'),
        (TYPE_MEMBER_ADDED, 'Added to Project'),
        (TYPE_STATUS_CHANGED, 'Status Updated'),
    ]

    recipient = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    message = models.CharField(max_length=300)
    notification_type = models.CharField(
        max_length=30,
        choices=TYPE_CHOICES,
        default=TYPE_PROJECT_UPDATED,
    )
    related_task = models.ForeignKey(
        'tasks.Task',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='notifications',
    )
    related_project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='notifications',
    )
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        state = 'Read' if self.is_read else 'Unread'
        return f"[{state}] {self.recipient.username}: {self.message[:40]}"
