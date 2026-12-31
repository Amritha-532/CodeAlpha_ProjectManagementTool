"""
URL routes for the custom TaskFlow Super Admin Dashboard (`/platform-admin/`).
All 4 stages integrated: Overview, Users, Projects, Tasks & Analytics,
Activity Logs, and Platform Settings.
"""

from django.urls import path
from . import views

app_name = 'platform_admin'

urlpatterns = [
    path('', views.overview_view, name='overview'),
    # Stage 2: User Management
    path('users/', views.users_list_view, name='users'),
    path('users/export/', views.users_export_csv_view, name='users_export'),
    path('users/<int:user_id>/', views.user_detail_view, name='user_detail'),
    path('users/<int:user_id>/toggle-active/', views.user_toggle_active_view, name='user_toggle_active'),
    path('users/<int:user_id>/toggle-staff/', views.user_toggle_staff_view, name='user_toggle_staff'),
    # Stage 3: Project Management
    path('projects/', views.projects_list_view, name='projects'),
    path('projects/export/', views.projects_export_csv_view, name='projects_export'),
    path('projects/<int:project_id>/', views.project_detail_view, name='project_detail'),
    path('projects/<int:project_id>/update-status/', views.project_update_status_view, name='project_update_status'),
    # Stage 4: Tasks & Analytics, Activity Logs, Platform Settings
    path('tasks/', views.tasks_list_view, name='tasks'),
    path('tasks/export/', views.tasks_export_csv_view, name='tasks_export'),
    path('tasks/<int:task_id>/', views.task_detail_view, name='task_detail'),
    path('activity/', views.activity_logs_view, name='activity'),
    path('activity/export/', views.activity_export_csv_view, name='activity_export'),
    path('settings/', views.settings_overview_view, name='settings'),
]
