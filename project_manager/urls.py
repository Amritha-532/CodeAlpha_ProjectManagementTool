"""
Root URL configuration for TaskFlow.
Routes requests to accounts, projects, tasks, and the Django admin site.
"""

from django.conf import settings
from django.contrib import admin
from django.contrib.staticfiles.urls import staticfiles_urlpatterns
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('platform-admin/', include('platform_admin.urls')),
    path('accounts/', include('accounts.urls')),
    path('tasks/', include('tasks.urls')),
    path('', include('projects.urls')),
]

if settings.DEBUG:
    urlpatterns += staticfiles_urlpatterns()
