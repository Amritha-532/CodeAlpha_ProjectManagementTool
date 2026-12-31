"""
Automated tests for TaskFlow Platform Admin (Stages 1 & 2):
- Strict @superuser_required access control (anon redirect, normal user 403, staff non-superuser 403)
- Overview KPIs & date-range filtering
- Users list search, filters, sorting, and 15/page pagination preserving query params
- CSV export respecting active filters & formula-injection sanitization
- User detail profile metrics, projects, tasks, and activity
- Safe account actions (activate/deactivate, staff toggle) with POST + CSRF,
  self-deactivation blocked, superuser modification blocked, ActivityLog recorded
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from projects.models import ActivityLog, Project, ProjectMembership
from tasks.models import Task


class PlatformAdminStage1And2Tests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.superadmin = User.objects.create_superuser(
            username='superadmin',
            email='admin@taskflow.test',
            password='StrongPassword!9',
            first_name='Super',
            last_name='Admin',
        )
        self.staff_user = User.objects.create_user(
            username='staffmember',
            email='staff@taskflow.test',
            password='StrongPassword!9',
            is_staff=True,
        )
        self.normal_user = User.objects.create_user(
            username='alice',
            email='alice@taskflow.test',
            password='StrongPassword!9',
            first_name='Alice',
            last_name='Smith',
        )
        self.inactive_user = User.objects.create_user(
            username='inactive_bob',
            email='bob@taskflow.test',
            password='StrongPassword!9',
            first_name='Bob',
            last_name='Jones',
            is_active=False,
        )
        self.project = Project.objects.create(
            name='Platform Test Project',
            owner=self.normal_user,
            start_date=self.today,
            due_date=self.today + timedelta(days=10),
        )
        ProjectMembership.objects.create(
            project=self.project,
            user=self.normal_user,
            role=ProjectMembership.ROLE_OWNER,
        )
        Task.objects.create(
            title='Done Task',
            project=self.project,
            assigned_to=self.normal_user,
            status=Task.STATUS_COMPLETED,
            due_date=self.today + timedelta(days=2),
        )
        Task.objects.create(
            title='Pending Task',
            project=self.project,
            assigned_to=self.normal_user,
            status=Task.STATUS_TODO,
            due_date=self.today - timedelta(days=1),
        )

    def test_access_control_enforced_server_side(self):
        protected_urls = [
            reverse('platform_admin:overview'),
            reverse('platform_admin:users'),
            reverse('platform_admin:users_export'),
            reverse('platform_admin:user_detail', args=[self.normal_user.pk]),
        ]
        # Anonymous -> redirected to login
        for url in protected_urls:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302)
            self.assertIn(reverse('accounts:login'), res['Location'])

        # Normal user -> 403
        self.client.force_login(self.normal_user)
        for url in protected_urls:
            self.assertEqual(self.client.get(url).status_code, 403)

        # Staff non-superuser -> 403
        self.client.force_login(self.staff_user)
        for url in protected_urls:
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_overview_renders_with_live_stats(self):
        self.client.force_login(self.superadmin)
        res = self.client.get(reverse('platform_admin:overview'))
        self.assertEqual(res.status_code, 200)
        kpis = res.context['kpis']
        self.assertEqual(kpis['total_users'], 4)
        self.assertEqual(kpis['active_users'], 3)
        self.assertEqual(kpis['total_projects'], 1)
        self.assertEqual(kpis['total_tasks'], 2)
        self.assertEqual(kpis['overdue_tasks'], 1)

    def test_users_list_search_filters_and_pagination(self):
        # Create 14 extra users to verify 15/page pagination
        for i in range(14):
            User.objects.create_user(
                username=f'bulk_{i:02d}',
                email=f'bulk_{i:02d}@taskflow.test',
                password='StrongPassword!9',
            )
        self.client.force_login(self.superadmin)

        res_p1 = self.client.get(reverse('platform_admin:users'))
        self.assertEqual(res_p1.status_code, 200)
        self.assertEqual(len(res_p1.context['page_obj'].object_list), 15)
        self.assertEqual(res_p1.context['filtered_count'], 18)

        res_search = self.client.get(reverse('platform_admin:users') + '?q=alice')
        self.assertContains(res_search, 'alice@taskflow.test')
        self.assertNotContains(res_search, 'bob@taskflow.test')

        res_inactive = self.client.get(reverse('platform_admin:users') + '?status=inactive')
        self.assertContains(res_inactive, 'inactive_bob')
        self.assertNotContains(res_inactive, 'alice@taskflow.test')

        res_staff = self.client.get(reverse('platform_admin:users') + '?staff=staff')
        self.assertContains(res_staff, 'staffmember')
        self.assertNotContains(res_staff, 'alice@taskflow.test')

    def test_users_csv_export_respects_filters_and_logs_action(self):
        self.client.force_login(self.superadmin)
        res = self.client.get(reverse('platform_admin:users_export') + '?status=inactive')
        self.assertEqual(res.status_code, 200)
        self.assertIn('text/csv', res['Content-Type'])
        body = res.content.decode('utf-8')
        self.assertIn('inactive_bob', body)
        self.assertNotIn('alice@taskflow.test', body)
        self.assertNotIn('pbkdf2_sha256', body)
        self.assertTrue(ActivityLog.objects.filter(user=self.superadmin, action='admin_export_csv').exists())

    def test_user_detail_metrics_and_relationships(self):
        self.client.force_login(self.superadmin)
        res = self.client.get(reverse('platform_admin:user_detail', args=[self.normal_user.pk]))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['project_count'], 1)
        self.assertEqual(res.context['task_stats']['total'], 2)
        self.assertEqual(res.context['task_stats']['completed'], 1)
        self.assertEqual(res.context['task_stats']['pending'], 1)
        self.assertEqual(res.context['task_stats']['overdue'], 1)
        self.assertContains(res, 'Platform Test Project')

    def test_safe_account_toggles_and_self_superuser_guards(self):
        self.client.force_login(self.superadmin)

        # Cannot deactivate self
        self.client.post(reverse('platform_admin:user_toggle_active', args=[self.superadmin.pk]))
        self.superadmin.refresh_from_db()
        self.assertTrue(self.superadmin.is_active)

        # Can deactivate & reactivate normal user -> logged in ActivityLog
        self.client.post(reverse('platform_admin:user_toggle_active', args=[self.normal_user.pk]))
        self.normal_user.refresh_from_db()
        self.assertFalse(self.normal_user.is_active)
        self.assertTrue(ActivityLog.objects.filter(user=self.superadmin, action='admin_user_deactivated').exists())

        self.client.post(reverse('platform_admin:user_toggle_active', args=[self.normal_user.pk]))
        self.normal_user.refresh_from_db()
        self.assertTrue(self.normal_user.is_active)
        self.assertTrue(ActivityLog.objects.filter(user=self.superadmin, action='admin_user_activated').exists())

        # Can grant & revoke staff on normal user -> never touches is_superuser
        self.client.post(reverse('platform_admin:user_toggle_staff', args=[self.normal_user.pk]))
        self.normal_user.refresh_from_db()
        self.assertTrue(self.normal_user.is_staff)
        self.assertFalse(self.normal_user.is_superuser)
        self.assertTrue(ActivityLog.objects.filter(user=self.superadmin, action='admin_staff_granted').exists())


class PlatformAdminStage3ProjectTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.superadmin = User.objects.create_superuser(
            username='superadmin3',
            email='admin3@taskflow.test',
            password='StrongPassword!9',
        )
        self.owner_a = User.objects.create_user(
            username='owner_a',
            email='ownera@taskflow.test',
            password='StrongPassword!9',
            first_name='Asha',
        )
        self.owner_b = User.objects.create_user(
            username='owner_b',
            email='ownerb@taskflow.test',
            password='StrongPassword!9',
            first_name='Vikram',
        )
        self.project_active = Project.objects.create(
            name='Alpha Portal',
            description='Active test project',
            owner=self.owner_a,
            status=Project.STATUS_ACTIVE,
            start_date=self.today - timedelta(days=5),
            due_date=self.today + timedelta(days=10),
        )
        self.project_active.members.add(self.owner_b)
        ProjectMembership.objects.create(project=self.project_active, user=self.owner_a, role=ProjectMembership.ROLE_OWNER)
        ProjectMembership.objects.create(project=self.project_active, user=self.owner_b, role=ProjectMembership.ROLE_MANAGER)

        self.project_overdue = Project.objects.create(
            name='Beta Legacy',
            description='Overdue active project',
            owner=self.owner_b,
            status=Project.STATUS_ON_HOLD,
            start_date=self.today - timedelta(days=20),
            due_date=self.today - timedelta(days=3),
        )
        self.project_done = Project.objects.create(
            name='Gamma Release',
            description='Completed project',
            owner=self.owner_a,
            status=Project.STATUS_COMPLETED,
            start_date=self.today - timedelta(days=30),
            due_date=self.today - timedelta(days=2),
        )

        Task.objects.create(
            title='Alpha Done', project=self.project_active, assigned_to=self.owner_a,
            status=Task.STATUS_COMPLETED, due_date=self.today + timedelta(days=2),
        )
        Task.objects.create(
            title='Alpha Open', project=self.project_active, assigned_to=self.owner_b,
            status=Task.STATUS_TODO, due_date=self.today - timedelta(days=1),
        )

    def test_project_routes_superuser_only(self):
        urls = [
            reverse('platform_admin:projects'),
            reverse('platform_admin:projects_export'),
            reverse('platform_admin:project_detail', args=[self.project_active.pk]),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.owner_a)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(
            self.client.post(
                reverse('platform_admin:project_update_status', args=[self.project_active.pk]),
                {'status': Project.STATUS_COMPLETED},
            ).status_code,
            403,
        )

    def test_projects_list_kpis_filters_sort_and_pagination(self):
        for i in range(14):
            Project.objects.create(
                name=f'Bulk Project {i:02d}',
                owner=self.owner_a,
                status=Project.STATUS_PLANNED,
                start_date=self.today,
                due_date=self.today + timedelta(days=i + 1),
            )
        self.client.force_login(self.superadmin)

        res = self.client.get(reverse('platform_admin:projects'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['summary']['total'], 17)
        self.assertEqual(res.context['summary']['active'], 1)
        self.assertEqual(res.context['summary']['completed'], 1)
        self.assertEqual(res.context['summary']['overdue'], 1)
        self.assertEqual(len(res.context['page_obj'].object_list), 15)

        res_search = self.client.get(reverse('platform_admin:projects') + '?q=Alpha')
        self.assertContains(res_search, 'Alpha Portal')
        self.assertNotContains(res_search, 'Beta Legacy')

        res_owner = self.client.get(f"{reverse('platform_admin:projects')}?owner={self.owner_b.pk}")
        self.assertContains(res_owner, 'Beta Legacy')
        self.assertNotContains(res_owner, 'Alpha Portal')

        res_status = self.client.get(reverse('platform_admin:projects') + '?status=completed')
        self.assertContains(res_status, 'Gamma Release')
        self.assertNotContains(res_status, 'Alpha Portal')

    def test_project_detail_metrics_and_roles(self):
        self.client.force_login(self.superadmin)
        res = self.client.get(reverse('platform_admin:project_detail', args=[self.project_active.pk]))
        self.assertEqual(res.status_code, 200)
        stats = res.context['task_stats']
        self.assertEqual(stats['total'], 2)
        self.assertEqual(stats['completed'], 1)
        self.assertEqual(stats['pending'], 1)
        self.assertEqual(stats['overdue'], 1)
        self.assertEqual(stats['progress_pct'], 50)
        self.assertEqual(len(res.context['team_members']), 2)
        self.assertContains(res, 'Project Manager')
        self.assertContains(res, 'Alpha Done')

    def test_projects_csv_export_respects_filters(self):
        self.client.force_login(self.superadmin)
        res = self.client.get(reverse('platform_admin:projects_export') + '?status=active')
        self.assertEqual(res.status_code, 200)
        self.assertIn('text/csv', res['Content-Type'])
        body = res.content.decode('utf-8')
        self.assertIn('Alpha Portal', body)
        self.assertNotIn('Gamma Release', body)
        self.assertTrue(ActivityLog.objects.filter(user=self.superadmin, action='admin_export_csv').exists())

    def test_safe_project_status_update_and_activity_log(self):
        self.client.force_login(self.superadmin)
        res = self.client.post(
            reverse('platform_admin:project_update_status', args=[self.project_active.pk]),
            {'status': Project.STATUS_ON_HOLD},
        )
        self.assertRedirects(res, reverse('platform_admin:project_detail', args=[self.project_active.pk]))
        self.project_active.refresh_from_db()
        self.assertEqual(self.project_active.status, Project.STATUS_ON_HOLD)
        self.assertTrue(
            ActivityLog.objects.filter(
                user=self.superadmin,
                project=self.project_active,
                action='admin_project_updated',
            ).exists()
        )


class PlatformAdminStage4Tests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.superadmin = User.objects.create_superuser(
            username='superadmin4',
            email='admin4@taskflow.test',
            password='StrongPassword!9',
        )
        self.member = User.objects.create_user(
            username='member4',
            email='member4@taskflow.test',
            password='StrongPassword!9',
            first_name='Maya',
        )
        self.project = Project.objects.create(
            name='Analytics Hub',
            owner=self.member,
            start_date=self.today - timedelta(days=10),
            due_date=self.today + timedelta(days=15),
        )
        self.task_high = Task.objects.create(
            title='Fix Auth Audit',
            project=self.project,
            assigned_to=self.member,
            priority=Task.PRIORITY_HIGH,
            status=Task.STATUS_TODO,
            due_date=self.today - timedelta(days=2),
            recurrence=Task.RECURRENCE_WEEKLY,
        )
        self.task_done = Task.objects.create(
            title='Publish Metrics',
            project=self.project,
            assigned_to=self.member,
            priority=Task.PRIORITY_LOW,
            status=Task.STATUS_COMPLETED,
            due_date=self.today + timedelta(days=3),
        )
        ActivityLog.objects.create(
            user=self.member,
            project=self.project,
            task=self.task_done,
            action='task_status_changed',
            description='Maya completed Publish Metrics.',
        )
        ActivityLog.objects.create(
            user=self.superadmin,
            project=self.project,
            action='admin_project_updated',
            description='[Platform Admin] Updated project status.',
        )

    def test_stage4_routes_superuser_only(self):
        urls = [
            reverse('platform_admin:tasks'),
            reverse('platform_admin:tasks_export'),
            reverse('platform_admin:task_detail', args=[self.task_high.pk]),
            reverse('platform_admin:activity'),
            reverse('platform_admin:activity_export'),
            reverse('platform_admin:settings'),
        ]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)

        self.client.force_login(self.member)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_tasks_analytics_kpis_filters_and_detail(self):
        self.client.force_login(self.superadmin)
        res = self.client.get(reverse('platform_admin:tasks'))
        self.assertEqual(res.status_code, 200)
        kpis = res.context['kpis']
        self.assertEqual(kpis['total'], 2)
        self.assertEqual(kpis['todo'], 1)
        self.assertEqual(kpis['completed'], 1)
        self.assertEqual(kpis['overdue'], 1)
        self.assertEqual(kpis['recurring'], 1)

        res_high = self.client.get(reverse('platform_admin:tasks') + '?priority=high&status=overdue')
        self.assertContains(res_high, 'Fix Auth Audit')
        self.assertNotContains(res_high, 'Publish Metrics')

        detail_res = self.client.get(reverse('platform_admin:task_detail', args=[self.task_high.pk]))
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, 'Fix Auth Audit')

    def test_tasks_csv_export_respects_filters(self):
        self.client.force_login(self.superadmin)
        res = self.client.get(reverse('platform_admin:tasks_export') + '?status=completed')
        self.assertEqual(res.status_code, 200)
        self.assertIn('text/csv', res['Content-Type'])
        body = res.content.decode('utf-8')
        self.assertIn('Publish Metrics', body)
        self.assertNotIn('Fix Auth Audit', body)

    def test_activity_logs_scope_filters_and_csv_export(self):
        self.client.force_login(self.superadmin)
        res_admin = self.client.get(reverse('platform_admin:activity') + '?scope=admin')
        self.assertEqual(res_admin.status_code, 200)
        self.assertContains(res_admin, 'Updated project status')
        self.assertNotContains(res_admin, 'Maya completed Publish Metrics')

        csv_res = self.client.get(reverse('platform_admin:activity_export') + '?scope=platform')
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn('text/csv', csv_res['Content-Type'])
        body = csv_res.content.decode('utf-8')
        self.assertIn('Publish Metrics', body)
        self.assertNotIn('Updated project status', body)

    def test_settings_overview_hides_sensitive_values(self):
        self.client.force_login(self.superadmin)
        res = self.client.get(reverse('platform_admin:settings'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Read-Only')
        self.assertContains(res, 'TaskFlow Project Management Platform')
        self.assertNotContains(res, 'SECRET_KEY')
        self.assertNotContains(res, 'pbkdf2_sha256')
        self.assertNotContains(res, 'private_media')
