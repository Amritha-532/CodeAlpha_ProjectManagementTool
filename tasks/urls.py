"""URL routes for tasks, subtasks, dependencies, comments, timers, attachments, timeline, and calendar."""

from django.urls import path
from . import views

app_name = 'tasks'

urlpatterns = [
    path('', views.task_list_view, name='task_list'),
    path('board/', views.task_board_view, name='task_board'),
    path('my/', views.my_tasks_view, name='my_tasks'),
    path('calendar/', views.calendar_view, name='calendar'),
    path('timeline/', views.timeline_view, name='timeline'),
    path('create/', views.task_create_view, name='task_create'),
    path('<int:pk>/', views.task_detail_view, name='task_detail'),
    path('<int:pk>/edit/', views.task_edit_view, name='task_edit'),
    path('<int:pk>/delete/', views.task_delete_view, name='task_delete'),
    path('<int:pk>/status/', views.task_update_status_view, name='task_update_status'),
    # Subtasks
    path('<int:task_pk>/subtasks/add/', views.subtask_create_view, name='subtask_create'),
    path('subtasks/<int:pk>/toggle/', views.subtask_toggle_view, name='subtask_toggle'),
    path('subtasks/<int:pk>/edit/', views.subtask_edit_view, name='subtask_edit'),
    path('subtasks/<int:pk>/delete/', views.subtask_delete_view, name='subtask_delete'),
    # Dependencies
    path('<int:task_pk>/dependencies/add/', views.dependency_add_view, name='dependency_add'),
    path('<int:task_pk>/dependencies/<int:prereq_pk>/remove/', views.dependency_remove_view, name='dependency_remove'),
    # Comments
    path('comments/<int:pk>/edit/', views.comment_edit_view, name='comment_edit'),
    path('comments/<int:pk>/delete/', views.comment_delete_view, name='comment_delete'),
    # Time Tracking
    path('<int:task_pk>/timer/', views.timer_action_view, name='timer_action'),
    path('<int:task_pk>/time/manual/', views.time_entry_manual_view, name='time_entry_manual'),
    path('time/<int:pk>/delete/', views.time_entry_delete_view, name='time_entry_delete'),
    # Private File Attachments
    path('<int:task_pk>/attachments/upload/', views.attachment_upload_view, name='attachment_upload'),
    path('attachments/<int:pk>/download/', views.attachment_download_view, name='attachment_download'),
    path('attachments/<int:pk>/delete/', views.attachment_delete_view, name='attachment_delete'),
    # AJAX API
    path('api/project-members/<int:project_id>/', views.project_members_api_view, name='project_members_api'),
]
