"""
Comprehensive automated tests for all TaskFlow v3 upgraded features:
- Subtasks & checklist progress
- Task dependencies & circular dependency prevention
- Recurring tasks (idempotent, no duplicates)
- Project templates customization & creation
- Task discussions: replies, edits, @username mention notifications
- Role-based access control (Owner vs Manager vs Team Member)
- Team workload metrics & reports (CSV + PDF)
- Advanced global search & combined filters
- Gantt timeline rendering
- Time tracking (live timer overlap prevention + pause/stop + manual entry)
- Secure private file attachments (validation + permission-checked download)
- Dark mode theme toggle persistence
"""

from datetime import timedelta
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from projects.models import Notification, Project, ProjectMembership, ProjectTemplate
from projects.utils import ensure_default_templates, generate_due_recurring_tasks
from tasks.models import Comment, Subtask, Task, TaskAttachment, TimeEntry


class TaskFlowUpgradeTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.owner = User.objects.create_user(username='owner', email='owner@tf.test', password='StrongPassword!9', first_name='Olivia')
        self.manager = User.objects.create_user(username='manager', email='mgr@tf.test', password='StrongPassword!9', first_name='Mason')
        self.member = User.objects.create_user(username='member', email='mem@tf.test', password='StrongPassword!9', first_name='Maya')
        self.outsider = User.objects.create_user(username='outsider', email='out@tf.test', password='StrongPassword!9', first_name='Owen')

        self.project = Project.objects.create(
            name='E-Commerce Platform',
            owner=self.owner,
            start_date=self.today - timedelta(days=5),
            due_date=self.today + timedelta(days=20),
        )
        self.project.members.add(self.manager, self.member)
        ProjectMembership.objects.create(project=self.project, user=self.owner, role=ProjectMembership.ROLE_OWNER)
        ProjectMembership.objects.create(project=self.project, user=self.manager, role=ProjectMembership.ROLE_MANAGER)
        ProjectMembership.objects.create(project=self.project, user=self.member, role=ProjectMembership.ROLE_MEMBER)

        self.task_a = Task.objects.create(
            title='Design Homepage',
            project=self.project,
            assigned_to=self.member,
            created_by=self.owner,
            start_date=self.today - timedelta(days=2),
            due_date=self.today + timedelta(days=4),
        )
        self.task_b = Task.objects.create(
            title='Develop Shopping Cart',
            project=self.project,
            assigned_to=self.manager,
            created_by=self.owner,
            start_date=self.today,
            due_date=self.today + timedelta(days=8),
        )

    def test_subtasks_crud_and_progress(self):
        self.client.force_login(self.member)
        self.client.post(reverse('tasks:subtask_create', args=[self.task_a.pk]), {'title': 'Header layout'})
        self.client.post(reverse('tasks:subtask_create', args=[self.task_a.pk]), {'title': 'Hero banner'})
        subs = list(self.task_a.subtasks.all())
        self.assertEqual(len(subs), 2)

        # AJAX toggle one subtask
        res = self.client.post(
            reverse('tasks:subtask_toggle', args=[subs[0].pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data['completed'], 1)
        self.assertEqual(data['total'], 2)
        self.assertEqual(data['progress'], 50)

        # Edit & delete second subtask
        self.client.post(reverse('tasks:subtask_edit', args=[subs[1].pk]), {'title': 'Hero section v2'})
        subs[1].refresh_from_db()
        self.assertEqual(subs[1].title, 'Hero section v2')
        self.client.post(reverse('tasks:subtask_delete', args=[subs[1].pk]))
        self.assertEqual(self.task_a.subtask_progress, 100)

    def test_task_dependencies_and_cycle_rejection(self):
        self.client.force_login(self.owner)
        # B depends on A -> OK
        self.client.post(reverse('tasks:dependency_add', args=[self.task_b.pk]), {'prerequisite_id': self.task_a.pk})
        self.assertTrue(self.task_b.is_blocked)

        # A depends on B -> MUST be rejected (circular dependency!)
        self.client.post(reverse('tasks:dependency_add', args=[self.task_a.pk]), {'prerequisite_id': self.task_b.pk})
        self.assertFalse(self.task_a.dependencies.filter(pk=self.task_b.pk).exists())

        # Self dependency -> rejected
        self.client.post(reverse('tasks:dependency_add', args=[self.task_a.pk]), {'prerequisite_id': self.task_a.pk})
        self.assertFalse(self.task_a.dependencies.filter(pk=self.task_a.pk).exists())

        # Completing A unblocks B
        self.task_a.status = Task.STATUS_COMPLETED
        self.task_a.save()
        self.assertFalse(self.task_b.is_blocked)

    def test_recurring_tasks_generate_once_without_duplicates(self):
        rec_task = Task.objects.create(
            title='Weekly Standup Notes',
            project=self.project,
            assigned_to=self.member,
            created_by=self.owner,
            due_date=self.today - timedelta(days=7),
            recurrence=Task.RECURRENCE_WEEKLY,
            next_recurrence_date=self.today,
        )
        Subtask.objects.create(task=rec_task, title='Share blockers', created_by=self.owner)

        first_count = generate_due_recurring_tasks(Project.objects.filter(pk=self.project.pk))
        second_count = generate_due_recurring_tasks(Project.objects.filter(pk=self.project.pk))
        self.assertEqual(first_count, 1)
        self.assertEqual(second_count, 0)  # Deduplicated!
        child = Task.objects.get(recurrence_parent=rec_task)
        self.assertEqual(child.subtasks.count(), 1)
        self.assertFalse(child.subtasks.first().is_completed)

    def test_project_templates_create_project_with_tasks(self):
        ensure_default_templates()
        tpl = ProjectTemplate.objects.get(name='Website Development')
        self.client.force_login(self.owner)
        res = self.client.post(reverse('projects:project_use_template', args=[tpl.pk]), {
            'name': 'Portfolio Site',
            'description': 'Personal developer site',
            'start_date': self.today,
            'due_date': self.today + timedelta(days=20),
            'include_tasks': ['0', '1'],
        })
        proj = Project.objects.get(name='Portfolio Site')
        self.assertRedirects(res, reverse('projects:project_detail', args=[proj.pk]))
        self.assertEqual(proj.tasks.count(), 2)
        self.assertTrue(Subtask.objects.filter(task__project=proj).exists())

    def test_comment_replies_edit_and_mentions(self):
        self.client.force_login(self.member)
        self.client.post(reverse('tasks:task_detail', args=[self.task_a.pk]), {
            'content': 'Hey @manager please review this wireframe!',
        })
        parent = Comment.objects.get(task=self.task_a, parent__isnull=True)
        self.assertTrue(
            Notification.objects.filter(
                recipient=self.manager,
                notification_type=Notification.TYPE_MENTION,
                related_task=self.task_a,
            ).exists()
        )

        # Reply by manager
        self.client.force_login(self.manager)
        self.client.post(reverse('tasks:task_detail', args=[self.task_a.pk]), {
            'content': 'Reviewed, looks sharp!',
            'parent_id': parent.pk,
        })
        self.assertEqual(parent.replies.count(), 1)

        # Member cannot edit manager's comment
        reply = parent.replies.first()
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(reverse('tasks:comment_edit', args=[reply.pk]), {'content': 'Hacked'}).status_code, 403)

        # Member CAN edit own comment
        self.client.post(reverse('tasks:comment_edit', args=[parent.pk]), {'content': 'Updated comment text'})
        parent.refresh_from_db()
        self.assertTrue(parent.is_edited)

    def test_rbac_manager_vs_member_vs_owner(self):
        # Manager can edit project info, cannot delete project or change roles
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse('projects:project_edit', args=[self.project.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse('projects:project_delete', args=[self.project.pk])).status_code, 403)
        self.assertEqual(
            self.client.post(reverse('projects:project_update_member_role', args=[self.project.pk, self.member.pk]), {'role': 'manager'}).status_code,
            403,
        )

        # Team Member cannot edit project or edit manager's task
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(reverse('projects:project_edit', args=[self.project.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('tasks:task_edit', args=[self.task_b.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('tasks:task_edit', args=[self.task_a.pk])).status_code, 200)

        # Owner can promote member -> manager
        self.client.force_login(self.owner)
        self.client.post(reverse('projects:project_update_member_role', args=[self.project.pk, self.member.pk]), {'role': 'manager'})
        self.assertEqual(self.project.get_user_role(self.member), ProjectMembership.ROLE_MANAGER)

    def test_workload_reports_and_exports(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse('projects:workload')).status_code, 200)
        self.assertEqual(self.client.get(reverse('projects:reports')).status_code, 200)

        for rtype in ('projects', 'tasks', 'completed', 'pending', 'workload'):
            csv_res = self.client.get(f"{reverse('projects:export_report')}?type={rtype}&format=csv")
            self.assertEqual(csv_res.status_code, 200)
            self.assertIn('text/csv', csv_res['Content-Type'])

            pdf_res = self.client.get(f"{reverse('projects:export_report')}?type={rtype}&format=pdf")
            self.assertEqual(pdf_res.status_code, 200)
            self.assertEqual(pdf_res['Content-Type'], 'application/pdf')
            self.assertTrue(pdf_res.content.startswith(b'%PDF'))

    def test_advanced_search_and_timeline(self):
        self.client.force_login(self.owner)
        res = self.client.get(f"{reverse('projects:search')}?q=Design&project={self.project.pk}&status=todo")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Design Homepage')
        self.assertNotContains(res, 'Develop Shopping Cart')

        tl_res = self.client.get(reverse('tasks:timeline'))
        self.assertEqual(tl_res.status_code, 200)
        self.assertContains(tl_res, 'Design Homepage')

    def test_time_tracking_prevents_overlap(self):
        self.client.force_login(self.member)
        self.client.post(reverse('tasks:timer_action', args=[self.task_a.pk]), {'action': 'start'})
        self.assertTrue(TimeEntry.objects.filter(user=self.member, task=self.task_a, is_running=True).exists())

        # Attempt starting overlapping timer on task B -> rejected!
        self.client.post(reverse('tasks:timer_action', args=[self.task_b.pk]), {'action': 'start'})
        self.assertFalse(TimeEntry.objects.filter(user=self.member, task=self.task_b, is_running=True).exists())

        # Pause and stop
        self.client.post(reverse('tasks:timer_action', args=[self.task_a.pk]), {'action': 'pause'})
        self.client.post(reverse('tasks:timer_action', args=[self.task_a.pk]), {'action': 'stop'})
        self.assertFalse(TimeEntry.objects.filter(user=self.member, is_running=True).exists())

        # Manual entry
        self.client.post(reverse('tasks:time_entry_manual', args=[self.task_a.pk]), {
            'hours': 1, 'minutes': 30, 'description': 'Wireframe revisions'
        })
        self.assertGreaterEqual(self.task_a.total_time_seconds, 5400)

    def test_secure_attachments_validation_and_permissions(self):
        self.client.force_login(self.member)
        # Reject unsupported extension (.exe)
        bad_file = SimpleUploadedFile('malware.exe', b'bad', content_type='application/octet-stream')
        self.client.post(reverse('tasks:attachment_upload', args=[self.task_a.pk]), {'file': bad_file})
        self.assertEqual(TaskAttachment.objects.count(), 0)

        # Accept valid PDF
        good_file = SimpleUploadedFile('spec.pdf', b'%PDF-1.4 test content', content_type='application/pdf')
        self.client.post(reverse('tasks:attachment_upload', args=[self.task_a.pk]), {'file': good_file})
        att = TaskAttachment.objects.first()
        self.assertIsNotNone(att)

        # Member can download; outsider gets 403
        dl_ok = self.client.get(reverse('tasks:attachment_download', args=[att.pk]))
        self.assertEqual(dl_ok.status_code, 200)
        dl_ok.close()

        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse('tasks:attachment_download', args=[att.pk])).status_code, 403)

        # Cleanup uploaded test file
        att.file.delete(save=False)

    def test_dark_mode_toggle_persists_in_db(self):
        self.client.force_login(self.owner)
        res = self.client.post(
            reverse('accounts:toggle_theme'),
            {'theme': 'dark'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['theme'], 'dark')
        self.owner.profile.refresh_from_db()
        self.assertEqual(self.owner.profile.theme_preference, 'dark')
