"""Django admin registrations for accounts app."""

from django.contrib import admin
from .models import UserProfile


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'job_title', 'avatar_color', 'updated_at')
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'user__email', 'job_title')
    list_filter = ('avatar_color',)
