"""Automated tests for authentication, registration, profile, settings, and team."""

from datetime import timedelta
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from projects.models import Project
from tasks.models import Task


class AccountsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='alice',
            email='alice@taskflow.test',
            password='StrongPassword!9',
            first_name='Alice',
            last_name='Smith',
        )

    def test_unauthenticated_redirect_to_login(self):
        response = self.client.get(reverse('projects:dashboard'))
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={reverse('projects:dashboard')}")

    def test_register_new_user_success(self):
        response = self.client.post(reverse('accounts:register'), {
            'full_name': 'Bob Builder',
            'username': 'bob',
            'email': 'bob@taskflow.test',
            'password': 'UniqueStrongPassword!2',
            'confirm_password': 'UniqueStrongPassword!2',
        })
        self.assertRedirects(response, reverse('projects:dashboard'))
        user = User.objects.get(username='bob')
        self.assertEqual(user.first_name, 'Bob')
        self.assertEqual(user.last_name, 'Builder')
        self.assertTrue(hasattr(user, 'profile'))

    def test_register_duplicate_username_and_email_rejected(self):
        response = self.client.post(reverse('accounts:register'), {
            'full_name': 'Alice Clone',
            'username': 'ALICE',
            'email': 'ALICE@taskflow.test',
            'password': 'UniqueStrongPassword!2',
            'confirm_password': 'UniqueStrongPassword!2',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already taken')
        self.assertContains(response, 'already exists')

    def test_register_weak_password_rejected(self):
        response = self.client.post(reverse('accounts:register'), {
            'full_name': 'Weak Pass',
            'username': 'weakuser',
            'email': 'weak@taskflow.test',
            'password': 'password',
            'confirm_password': 'password',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context['form'], 'password', 'This password is too common.')

    def test_login_by_username_and_email(self):
        res_user = self.client.post(reverse('accounts:login'), {
            'identifier': 'alice',
            'password': 'StrongPassword!9',
        })
        self.assertRedirects(res_user, reverse('projects:dashboard'))
        self.client.post(reverse('accounts:logout'))

        res_email = self.client.post(reverse('accounts:login'), {
            'identifier': 'alice@taskflow.test',
            'password': 'StrongPassword!9',
        })
        self.assertRedirects(res_email, reverse('projects:dashboard'))

    def test_invalid_login_shows_error(self):
        response = self.client.post(reverse('accounts:login'), {
            'identifier': 'alice',
            'password': 'WrongPassword123',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Invalid email/username or password')

    def test_profile_and_password_update(self):
        self.client.force_login(self.user)
        res = self.client.post(reverse('accounts:profile'), {
            'full_name': 'Alice Johnson',
            'email': 'alice.j@taskflow.test',
            'job_title': 'Lead Engineer',
            'bio': 'Building TaskFlow.',
            'avatar_color': '#172554',
        })
        self.assertRedirects(res, reverse('accounts:profile'))
        self.user.refresh_from_db()
        self.assertEqual(self.user.last_name, 'Johnson')
        self.assertEqual(self.user.profile.job_title, 'Lead Engineer')

        # Password change keeps user logged in
        pw_res = self.client.post(reverse('accounts:settings'), {
            'action': 'change_password',
            'old_password': 'StrongPassword!9',
            'new_password1': 'EvenStrongerPass!42',
            'new_password2': 'EvenStrongerPass!42',
        })
        self.assertRedirects(pw_res, reverse('accounts:settings'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('EvenStrongerPass!42'))

    def test_team_directory_scopes_to_accessible_projects(self):
        teammate = User.objects.create_user(username='team', email='team@test.com', password='StrongPassword!9')
        stranger = User.objects.create_user(username='stranger', email='stranger@test.com', password='StrongPassword!9')

        today = timezone.localdate()
        shared = Project.objects.create(
            name='Shared Project', owner=self.user, start_date=today, due_date=today + timedelta(days=5)
        )
        shared.members.add(teammate)

        private = Project.objects.create(
            name='Stranger Private', owner=stranger, start_date=today, due_date=today + timedelta(days=5)
        )
        Task.objects.create(
            title='Shared Task', project=shared, assigned_to=teammate, due_date=today + timedelta(days=2), status='completed'
        )
        Task.objects.create(
            title='Private Task', project=private, assigned_to=stranger, due_date=today + timedelta(days=2)
        )

        self.client.force_login(self.user)
        response = self.client.get(reverse('accounts:team'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'team')
        self.assertNotContains(response, 'stranger')
