"""
Models for user profiles in TaskFlow.

Extends Django's built-in User model with a OneToOne UserProfile for display
metadata, avatar styling, and persisted light/dark theme preference.
"""

from django.contrib.auth.models import User
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver


class UserProfile(models.Model):
    AVATAR_COLORS = [
        ('#6366F1', 'Indigo'),
        ('#172554', 'Navy'),
        ('#0EA5E9', 'Sky Blue'),
        ('#16A34A', 'Emerald'),
        ('#F59E0B', 'Amber'),
        ('#EF4444', 'Coral Red'),
        ('#8B5CF6', 'Violet'),
        ('#0F766E', 'Teal'),
    ]

    THEME_LIGHT = 'light'
    THEME_DARK = 'dark'
    THEME_CHOICES = [
        (THEME_LIGHT, 'Light'),
        (THEME_DARK, 'Dark'),
    ]

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    job_title = models.CharField(max_length=100, blank=True, default='Team Member')
    bio = models.TextField(max_length=400, blank=True)
    avatar_color = models.CharField(
        max_length=7,
        choices=AVATAR_COLORS,
        default='#6366F1',
    )
    theme_preference = models.CharField(
        max_length=10,
        choices=THEME_CHOICES,
        default=THEME_LIGHT,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['user__first_name', 'user__username']

    def __str__(self):
        return f"{self.display_name} Profile"

    @property
    def display_name(self):
        full_name = self.user.get_full_name().strip()
        return full_name if full_name else self.user.username

    @property
    def initials(self):
        full_name = self.user.get_full_name().strip()
        if full_name:
            parts = full_name.split()
            if len(parts) >= 2:
                return f"{parts[0][0]}{parts[-1][0]}".upper()
            return parts[0][:2].upper()
        return self.user.username[:2].upper()


@receiver(post_save, sender=User)
def create_or_update_user_profile(sender, instance, created, **kwargs):
    """Ensure every User always has an associated UserProfile."""
    if created:
        color_index = instance.pk % len(UserProfile.AVATAR_COLORS)
        UserProfile.objects.get_or_create(
            user=instance,
            defaults={'avatar_color': UserProfile.AVATAR_COLORS[color_index][0]},
        )
    else:
        if not hasattr(instance, 'profile'):
            UserProfile.objects.create(user=instance)
