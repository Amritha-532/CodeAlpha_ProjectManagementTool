"""URL routes for dashboard, projects, templates, workload, reports, notifications, and search."""

from django.urls import path
from . import views

app_name = 'projects'

urlpatterns = [
    path('', views.dashboard_view, name='dashboard'),
    path('projects/', views.project_list_view, name='project_list'),
    path('projects/create/', views.project_create_view, name='project_create'),
    path('projects/templates/', views.project_templates_view, name='project_templates'),
    path('projects/templates/<int:pk>/use/', views.project_use_template_view, name='project_use_template'),
    path('projects/<int:pk>/', views.project_detail_view, name='project_detail'),
    path('projects/<int:pk>/edit/', views.project_edit_view, name='project_edit'),
    path('projects/<int:pk>/delete/', views.project_delete_view, name='project_delete'),
    path('projects/<int:pk>/members/add/', views.project_add_member_view, name='project_add_member'),
    path('projects/<int:pk>/members/<int:user_id>/role/', views.project_update_member_role_view, name='project_update_member_role'),
    path('projects/<int:pk>/members/<int:user_id>/remove/', views.project_remove_member_view, name='project_remove_member'),
    path('workload/', views.workload_view, name='workload'),
    path('reports/', views.reports_view, name='reports'),
    path('reports/export/', views.export_report_view, name='export_report'),
    path('notifications/', views.notifications_view, name='notifications'),
    path('notifications/<int:pk>/read/', views.notification_mark_read_view, name='notification_mark_read'),
    path('notifications/read-all/', views.notifications_mark_all_read_view, name='notifications_mark_all_read'),
    path('search/', views.global_search_view, name='search'),
]
