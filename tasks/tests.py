"""Automated tests for tasks, Kanban updates, comments, My Tasks, and calendar."""

from datetime import timedelta
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from projects.models import Notification, Project
from .models import Comment, Task


class TasksAndCollaborationTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.owner = User.objects.create_user(username='owner', email='owner@test.com', password='StrongPassword!9')
        self.member = User.objects.create_user(username='member', email='member@test.com', password='StrongPassword!9')
        self.outsider = User.objects.create_user(username='outsider', email='outsider@test.com', password='StrongPassword!9')

        self.project = Project.objects.create(
            name='TaskFlow Core',
            owner=self.owner,
            start_date=self.today,
            due_date=self.today + timedelta(days=20),
        )
        self.project.members.add(self.member)

    def test_create_task_and_assign_notification(self):
        self.client.force_login(self.owner)
        res = self.client.post(reverse('tasks:task_create'), {
            'title': 'Build Kanban board',
            'description': 'Three-column responsive board',
            'project': self.project.pk,
            'assigned_to': self.member.pk,
            'priority': 'high',
            'status': 'todo',
            'due_date': self.today + timedelta(days=3),
        })
        task = Task.objects.get(title='Build Kanban board')
        self.assertRedirects(res, reverse('tasks:task_detail', args=[task.pk]))
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.member,
                related_task=task,
                notification_type=Notification.TYPE_TASK_ASSIGNED,
            ).exists()
        )

    def test_cannot_assign_task_to_non_member(self):
        self.client.force_login(self.owner)
        res = self.client.post(reverse('tasks:task_create'), {
            'title': 'Invalid Assign',
            'project': self.project.pk,
            'assigned_to': self.outsider.pk,
            'priority': 'medium',
            'status': 'todo',
            'due_date': self.today + timedelta(days=2),
        })
        self.assertEqual(res.status_code, 200)
        self.assertFalse(Task.objects.filter(title='Invalid Assign').exists())

    def test_status_update_ajax_and_standard(self):
        task = Task.objects.create(
            title='API Endpoint',
            project=self.project,
            assigned_to=self.member,
            created_by=self.owner,
            due_date=self.today + timedelta(days=4),
        )
        self.client.force_login(self.member)

        # AJAX drag-and-drop update
        ajax_res = self.client.post(
            reverse('tasks:task_update_status', args=[task.pk]),
            {'status': 'in_progress'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(ajax_res.status_code, 200)
        payload = ajax_res.json()
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['status'], 'in_progress')

        # Mark completed via form POST
        self.client.post(reverse('tasks:task_update_status', args=[task.pk]), {'status': 'completed'})
        task.refresh_from_db()
        self.assertEqual(task.status, 'completed')
        self.assertEqual(self.project.progress_percentage, 100)

    def test_outsider_cannot_access_or_modify_task(self):
        task = Task.objects.create(
            title='Secret Task',
            project=self.project,
            created_by=self.owner,
            due_date=self.today + timedelta(days=2),
        )
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse('tasks:task_detail', args=[task.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('tasks:task_edit', args=[task.pk])).status_code, 403)
        self.assertEqual(
            self.client.post(reverse('tasks:task_update_status', args=[task.pk]), {'status': 'completed'}).status_code,
            403,
        )
        self.assertEqual(self.client.post(reverse('tasks:task_delete', args=[task.pk])).status_code, 403)

    def test_comments_and_notifications(self):
        task = Task.objects.create(
            title='Review PR',
            project=self.project,
            assigned_to=self.owner,
            created_by=self.owner,
            due_date=self.today + timedelta(days=1),
        )
        self.client.force_login(self.member)
        res = self.client.post(reverse('tasks:task_detail', args=[task.pk]), {
            'content': 'Looks great, left two small notes!',
        })
        self.assertRedirects(res, reverse('tasks:task_detail', args=[task.pk]))
        self.assertEqual(Comment.objects.filter(task=task).count(), 1)
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.owner,
                related_task=task,
                notification_type=Notification.TYPE_COMMENT,
            ).exists()
        )

    def test_my_tasks_and_calendar_views(self):
        Task.objects.create(
            title='Due Today Task', project=self.project, assigned_to=self.member,
            status='todo', due_date=self.today
        )
        Task.objects.create(
            title='Overdue Mine', project=self.project, assigned_to=self.member,
            status='in_progress', due_date=self.today - timedelta(days=2)
        )
        Task.objects.create(
            title='Owner Only Task', project=self.project, assigned_to=self.owner,
            status='todo', due_date=self.today
        )
        self.client.force_login(self.member)
        today_res = self.client.get(reverse('tasks:my_tasks') + '?tab=today')
        self.assertContains(today_res, 'Due Today Task')
        self.assertNotContains(today_res, 'Owner Only Task')

        overdue_res = self.client.get(reverse('tasks:my_tasks') + '?tab=overdue')
        self.assertContains(overdue_res, 'Overdue Mine')

        cal_res = self.client.get(f"{reverse('tasks:calendar')}?year={self.today.year}&month={self.today.month}")
        self.assertEqual(cal_res.status_code, 200)
        self.assertContains(cal_res, 'Due Today Task')

    def test_project_members_api_permissions(self):
        self.client.force_login(self.member)
        ok_res = self.client.get(reverse('tasks:project_members_api', args=[self.project.pk]))
        self.assertEqual(ok_res.status_code, 200)
        self.assertEqual(len(ok_res.json()['members']), 2)

        self.client.force_login(self.outsider)
        bad_res = self.client.get(reverse('tasks:project_members_api', args=[self.project.pk]))
        self.assertEqual(bad_res.status_code, 403)

    def test_board_and_list_pages_render(self):
        Task.objects.create(
            title='Sample List Task', project=self.project, assigned_to=self.member,
            priority='high', status='todo', due_date=self.today + timedelta(days=3)
        )
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(reverse('tasks:task_board')).status_code, 200)
        list_res = self.client.get(reverse('tasks:task_list') + '?priority=high')
        self.assertEqual(list_res.status_code, 200)
        self.assertContains(list_res, 'Sample List Task')
