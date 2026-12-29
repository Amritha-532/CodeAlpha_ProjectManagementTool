"""
Management command to process TaskFlow scheduled jobs:
- Generate due recurring task instances (idempotent)
- Send approaching-deadline and overdue task notifications

Usage:
    python manage.py process_reminders
"""

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from projects.utils import generate_due_recurring_tasks, sync_upcoming_deadline_notifications


class Command(BaseCommand):
    help = 'Generate due recurring tasks and send deadline/overdue notifications.'

    def handle(self, *args, **options):
        created = generate_due_recurring_tasks()
        users = User.objects.filter(is_active=True)
        for user in users:
            sync_upcoming_deadline_notifications(user)
        self.stdout.write(
            self.style.SUCCESS(
                f'Processed reminders for {users.count()} users and generated {created} recurring task(s).'
            )
        )
