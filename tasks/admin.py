"""Django admin registrations for tasks app."""

from django.contrib import admin
from .models import Comment, Subtask, Task, TaskAttachment, TimeEntry


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ('title', 'project', 'assigned_to', 'priority', 'status', 'recurrence', 'due_date')
    list_filter = ('status', 'priority', 'recurrence', 'due_date', 'project')
    search_fields = ('title', 'description', 'assigned_to__username', 'project__name')
    filter_horizontal = ('dependencies',)


@admin.register(Subtask)
class SubtaskAdmin(admin.ModelAdmin):
    list_display = ('title', 'task', 'is_completed', 'order', 'created_at')
    list_filter = ('is_completed',)
    search_fields = ('title', 'task__title')


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ('task', 'user', 'parent', 'is_edited', 'created_at')
    list_filter = ('is_edited', 'created_at')
    search_fields = ('content', 'user__username', 'task__title')


@admin.register(TimeEntry)
class TimeEntryAdmin(admin.ModelAdmin):
    list_display = ('task', 'user', 'duration_seconds', 'is_running', 'is_paused', 'created_at')
    list_filter = ('is_running', 'is_paused', 'created_at')
    search_fields = ('task__title', 'user__username', 'description')


@admin.register(TaskAttachment)
class TaskAttachmentAdmin(admin.ModelAdmin):
    list_display = ('original_filename', 'task', 'uploaded_by', 'file_size', 'uploaded_at')
    search_fields = ('original_filename', 'task__title', 'uploaded_by__username')
