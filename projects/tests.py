"""Automated tests for projects, permissions, dashboard stats, and notifications."""

from datetime import timedelta
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from tasks.models import Task
from .models import Notification, Project


class ProjectsAndDashboardTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.owner = User.objects.create_user(username='owner', email='owner@test.com', password='StrongPassword!9')
        self.member = User.objects.create_user(username='member', email='member@test.com', password='StrongPassword!9')
        self.outsider = User.objects.create_user(username='outsider', email='outsider@test.com', password='StrongPassword!9')

        self.project = Project.objects.create(
            name='Alpha Launch',
            description='Primary launch project',
            owner=self.owner,
            start_date=self.today,
            due_date=self.today + timedelta(days=14),
            status=Project.STATUS_ACTIVE,
        )
        self.project.members.add(self.member)

    def test_create_project_sets_owner_and_validates_dates(self):
        self.client.force_login(self.owner)
        # Invalid due date before start date
        bad = self.client.post(reverse('projects:project_create'), {
            'name': 'Bad Dates',
            'description': 'Should fail',
            'start_date': self.today,
            'due_date': self.today - timedelta(days=2),
            'status': 'active',
        })
        self.assertEqual(bad.status_code, 200)
        self.assertContains(bad, 'Due date cannot be before the start date.')

        # Valid project creation
        ok = self.client.post(reverse('projects:project_create'), {
            'name': 'Beta App',
            'description': 'Mobile rollout',
            'start_date': self.today,
            'due_date': self.today + timedelta(days=10),
            'status': 'active',
            'members': [self.member.pk],
        })
        beta = Project.objects.get(name='Beta App')
        self.assertEqual(beta.owner, self.owner)
        self.assertRedirects(ok, reverse('projects:project_detail', args=[beta.pk]))
        self.assertTrue(Notification.objects.filter(recipient=self.member, related_project=beta).exists())

    def test_project_access_permissions(self):
        # Outsider cannot view, edit, delete, or add members
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse('projects:project_detail', args=[self.project.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('projects:project_edit', args=[self.project.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse('projects:project_delete', args=[self.project.pk])).status_code, 403)

        # Member can view but cannot edit or delete
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(reverse('projects:project_detail', args=[self.project.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('projects:project_edit', args=[self.project.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse('projects:project_delete', args=[self.project.pk])).status_code, 403)

    def test_owner_can_add_and_remove_members(self):
        self.outsider.email = 'outsider@test.local'
        self.outsider.save()
        self.client.force_login(self.owner)
        add_res = self.client.post(
            reverse('projects:project_add_member', args=[self.project.pk]),
            {'user': 'outsider@test.local'},
        )
        self.assertEqual(add_res.status_code, 302)
        self.assertTrue(self.project.members.filter(pk=self.outsider.pk).exists())

        Task.objects.create(
            title='Assigned to outsider',
            project=self.project,
            assigned_to=self.outsider,
            due_date=self.today + timedelta(days=5),
        )
        rem_res = self.client.post(
            reverse('projects:project_remove_member', args=[self.project.pk, self.outsider.pk]),
        )
        self.assertEqual(rem_res.status_code, 302)
        self.assertFalse(self.project.members.filter(pk=self.outsider.pk).exists())
        self.assertIsNone(Task.objects.get(title='Assigned to outsider').assigned_to)

    def test_dashboard_dynamic_stats_and_progress(self):
        Task.objects.create(
            title='Done Task', project=self.project, assigned_to=self.owner,
            status='completed', due_date=self.today + timedelta(days=2)
        )
        Task.objects.create(
            title='Overdue Task', project=self.project, assigned_to=self.member,
            status='todo', due_date=self.today - timedelta(days=3)
        )
        self.assertEqual(self.project.progress_percentage, 50)

        self.client.force_login(self.owner)
        res = self.client.get(reverse('projects:dashboard'))
        self.assertEqual(res.status_code, 200)
        stats = res.context['stats']
        self.assertEqual(stats['total_projects'], 1)
        self.assertEqual(stats['active_projects'], 1)
        self.assertEqual(stats['total_tasks'], 2)
        self.assertEqual(stats['completed_tasks'], 1)
        self.assertEqual(stats['pending_tasks'], 1)
        self.assertEqual(stats['overdue_tasks'], 1)

    def test_mark_notifications_read(self):
        n = Notification.objects.create(
            recipient=self.owner,
            message='Test notification',
            notification_type=Notification.TYPE_PROJECT_UPDATED,
            related_project=self.project,
        )
        self.client.force_login(self.owner)
        self.client.post(reverse('projects:notification_mark_read', args=[n.pk]))
        n.refresh_from_db()
        self.assertTrue(n.is_read)

    def test_owner_delete_project(self):
        self.client.force_login(self.owner)
        res = self.client.post(reverse('projects:project_delete', args=[self.project.pk]))
        self.assertRedirects(res, reverse('projects:project_list'))
        self.assertFalse(Project.objects.filter(pk=self.project.pk).exists())
