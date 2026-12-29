"""
Optional management command to populate realistic sample demo data for TaskFlow
presentations and screenshots.

Usage:
    python manage.py seed_demo

Note: Running this is completely optional and clearly separated from normal
database migrations. All demo accounts use password: DemoUser@2026
"""

from datetime import timedelta
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.utils import timezone

from projects.models import ActivityLog, Notification, Project
from tasks.models import Comment, Task


class Command(BaseCommand):
    help = 'Create optional demo users, projects, tasks, comments, and notifications for TaskFlow.'

    def handle(self, *args, **options):
        today = timezone.localdate()

        users_data = [
            ('demo_pm', 'Aarav', 'Mehta', 'aarav@taskflow.demo', 'Project Manager', '#172554'),
            ('demo_dev', 'Priya', 'Sharma', 'priya@taskflow.demo', 'Full Stack Developer', '#6366F1'),
            ('demo_design', 'Rohan', 'Kapoor', 'rohan@taskflow.demo', 'UI/UX Designer', '#0EA5E9'),
        ]

        users = {}
        for username, first, last, email, title, color in users_data:
            user, created = User.objects.get_or_create(
                username=username,
                defaults={'first_name': first, 'last_name': last, 'email': email},
            )
            if created:
                user.set_password('DemoUser@2026')
                user.save()
            profile = user.profile
            profile.job_title = title
            profile.avatar_color = color
            profile.save()
            users[username] = user

        pm, dev, designer = users['demo_pm'], users['demo_dev'], users['demo_design']

        p1, _ = Project.objects.get_or_create(
            name='TaskFlow Marketing Website',
            owner=pm,
            defaults={
                'description': 'Design and launch the responsive SaaS landing page, pricing section, and onboarding guide.',
                'start_date': today - timedelta(days=10),
                'due_date': today + timedelta(days=12),
                'status': Project.STATUS_ACTIVE,
            },
        )
        p1.members.add(dev, designer)

        p2, _ = Project.objects.get_or_create(
            name='Mobile App v2.0',
            owner=pm,
            defaults={
                'description': 'Improve push notifications, offline task caching, and dark mode support.',
                'start_date': today - timedelta(days=5),
                'due_date': today + timedelta(days=28),
                'status': Project.STATUS_ACTIVE,
            },
        )
        p2.members.add(dev)

        p3, _ = Project.objects.get_or_create(
            name='Q1 Internship Portal',
            owner=dev,
            defaults={
                'description': 'Documentation hub and submission tracker for incoming engineering interns.',
                'start_date': today - timedelta(days=20),
                'due_date': today - timedelta(days=2),
                'status': Project.STATUS_COMPLETED,
            },
        )
        p3.members.add(pm, designer)

        tasks_seed = [
            (p1, 'Design hero section wireframe', designer, pm, 'high', 'completed', today - timedelta(days=3)),
            (p1, 'Build responsive navigation bar', dev, pm, 'medium', 'completed', today - timedelta(days=1)),
            (p1, 'Write SaaS feature copy', pm, pm, 'medium', 'in_progress', today + timedelta(days=2)),
            (p1, 'Optimize images & Lighthouse score', dev, pm, 'high', 'todo', today + timedelta(days=5)),
            (p1, 'QA check across mobile viewports', designer, pm, 'low', 'todo', today + timedelta(days=9)),
            (p2, 'Audit notification payload sizes', dev, pm, 'high', 'in_progress', today - timedelta(days=1)),
            (p2, 'Draft dark mode color tokens', dev, pm, 'medium', 'todo', today),
            (p2, 'Integrate offline SQLite sync', dev, pm, 'high', 'todo', today + timedelta(days=14)),
            (p3, 'Publish GitHub submission checklist', dev, dev, 'low', 'completed', today - timedelta(days=5)),
        ]

        created_tasks = []
        for proj, title, assignee, creator, prio, status, due in tasks_seed:
            t, _ = Task.objects.get_or_create(
                project=proj,
                title=title,
                defaults={
                    'description': f'Demo task for {proj.name}. Replace or edit as needed.',
                    'assigned_to': assignee,
                    'created_by': creator,
                    'priority': prio,
                    'status': status,
                    'due_date': due,
                },
            )
            created_tasks.append(t)

        if created_tasks:
            Comment.objects.get_or_create(
                task=created_tasks[2],
                user=designer,
                content='Updated the headline spacing to match the approved hero wireframe.',
            )
            ActivityLog.objects.get_or_create(
                user=pm,
                project=p1,
                action='project_created',
                description=f'Aarav Mehta created demo project "{p1.name}".',
            )
            Notification.objects.get_or_create(
                recipient=pm,
                related_task=created_tasks[2],
                notification_type=Notification.TYPE_COMMENT,
                defaults={
                    'message': 'Rohan Kapoor commented on "Write SaaS feature copy".',
                    'related_project': p1,
                },
            )

        self.stdout.write(self.style.SUCCESS(
            'Demo data ready! Sign in with username "demo_pm", "demo_dev", or "demo_design" (password: DemoUser@2026).'
        ))
