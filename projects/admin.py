"""Django admin registrations for projects app."""

from django.contrib import admin
from .models import ActivityLog, Notification, Project, ProjectMembership, ProjectTemplate


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner', 'status', 'start_date', 'due_date', 'created_at')
    list_filter = ('status', 'due_date')
    search_fields = ('name', 'description', 'owner__username')
    filter_horizontal = ('members',)


@admin.register(ProjectMembership)
class ProjectMembershipAdmin(admin.ModelAdmin):
    list_display = ('project', 'user', 'role', 'created_at')
    list_filter = ('role',)
    search_fields = ('project__name', 'user__username')


@admin.register(ProjectTemplate)
class ProjectTemplateAdmin(admin.ModelAdmin):
    list_display = ('name', 'category', 'default_duration_days', 'created_at')
    search_fields = ('name', 'category', 'description')


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ('action', 'user', 'project', 'task', 'created_at')
    list_filter = ('action', 'created_at')
    search_fields = ('description', 'user__username', 'project__name')
    readonly_fields = ('created_at',)


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('recipient', 'notification_type', 'is_read', 'created_at')
    list_filter = ('notification_type', 'is_read', 'created_at')
    search_fields = ('message', 'recipient__username')
