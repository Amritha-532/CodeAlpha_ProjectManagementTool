"""
Views for user authentication, registration, profile, settings, and team directory.
"""

import hashlib

from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from django.http import JsonResponse
from projects.utils import get_accessible_projects
from .forms import LoginForm, ProfileUpdateForm, RegistrationForm, StyledPasswordChangeForm
from .models import UserProfile


def login_view(request):
    """Split-screen login page supporting email or username login."""
    if request.user.is_authenticated:
        return redirect('projects:dashboard')

    if request.method == 'POST':
        form = LoginForm(request=request, data=request.POST)
        name = request.POST.get('username', '').strip().lower()
        key = 'login-fail:' + hashlib.sha256(name.encode()).hexdigest()
        if cache.get(key, 0) >= 5:
            messages.error(request, 'Too many failed attempts. Try again in 15 minutes.')
            return redirect('accounts:login')
        if form.is_valid():
            cache.delete(key)
            user = form.get_user()
            login(request, user)
            if not form.cleaned_data.get('remember_me'):
                request.session.set_expiry(0)  # Expire when browser closes
            else:
                request.session.set_expiry(60 * 60 * 24 * 14)  # 14 days

            display = user.get_full_name().strip() or user.username
            messages.success(request, f'Welcome back, {display}!')

            next_url = request.POST.get('next') or request.GET.get('next')
            if next_url and url_has_allowed_host_and_scheme(
                url=next_url,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(next_url)
            return redirect('projects:dashboard')
        cache.set(key, cache.get(key, 0) + 1, 15 * 60)
    else:
        form = LoginForm(request=request)

    return render(request, 'accounts/login.html', {
        'form': form,
        'next': request.GET.get('next', ''),
    })


def register_view(request):
    """User registration page with duplicate and password strength checks."""
    if request.user.is_authenticated:
        return redirect('projects:dashboard')

    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            display = user.get_full_name().strip() or user.username
            messages.success(
                request,
                f'Account created successfully! Welcome to TaskFlow, {display}.',
            )
            return redirect('projects:dashboard')
    else:
        form = RegistrationForm()

    return render(request, 'accounts/register.html', {'form': form})


@login_required
@require_POST
def logout_view(request):
    """Log out the current user safely via POST with CSRF protection."""
    logout(request)
    messages.info(request, 'You have been signed out successfully.')
    return redirect('accounts:login')


@login_required
def profile_view(request):
    """View and edit user profile details."""
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    accessible_projects = get_accessible_projects(request.user)

    if request.method == 'POST':
        form = ProfileUpdateForm(request.POST, instance=profile, user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Your profile has been updated.')
            return redirect('accounts:profile')
    else:
        form = ProfileUpdateForm(instance=profile, user=request.user)

    stats = {
        'projects_count': accessible_projects.count(),
        'assigned_tasks': request.user.assigned_tasks.filter(project__in=accessible_projects).count(),
        'completed_tasks': request.user.assigned_tasks.filter(
            project__in=accessible_projects,
            status='completed',
        ).count(),
    }

    return render(request, 'accounts/profile.html', {
        'page_title': 'My Profile',
        'form': form,
        'profile': profile,
        'stats': stats,
    })


@login_required
def settings_view(request):
    """Account settings page for profile updates and password changes."""
    profile, _ = UserProfile.objects.get_or_create(user=request.user)

    profile_form = ProfileUpdateForm(instance=profile, user=request.user)
    password_form = StyledPasswordChangeForm(user=request.user)

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'update_profile':
            profile_form = ProfileUpdateForm(request.POST, instance=profile, user=request.user)
            if profile_form.is_valid():
                profile_form.save()
                messages.success(request, 'Profile details updated successfully.')
                return redirect('accounts:settings')
        elif action == 'change_password':
            password_form = StyledPasswordChangeForm(user=request.user, data=request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, 'Your password has been changed successfully.')
                return redirect('accounts:settings')

    return render(request, 'accounts/settings.html', {
        'page_title': 'Settings',
        'profile_form': profile_form,
        'password_form': password_form,
        'profile': profile,
    })


@login_required
def team_view(request):
    """
    Display collaborators participating in projects accessible to the logged-in user.
    Task counts are scoped strictly to accessible projects so private data stays hidden.
    """
    accessible_projects = get_accessible_projects(request.user)
    query = request.GET.get('q', '').strip()

    members = (
        User.objects.filter(
            Q(id=request.user.id)
            | Q(owned_projects__in=accessible_projects)
            | Q(member_projects__in=accessible_projects)
        )
        .select_related('profile')
        .distinct()
    )

    if query:
        members = members.filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(email__icontains=query)
            | Q(profile__job_title__icontains=query)
        )

    members = members.annotate(
        assigned_count=Count(
            'assigned_tasks',
            filter=Q(assigned_tasks__project__in=accessible_projects),
            distinct=True,
        ),
        completed_count=Count(
            'assigned_tasks',
            filter=Q(
                assigned_tasks__project__in=accessible_projects,
                assigned_tasks__status='completed',
            ),
            distinct=True,
        ),
        shared_projects_count=Count(
            'member_projects',
            filter=Q(member_projects__in=accessible_projects),
            distinct=True,
        ),
    ).order_by('first_name', 'username')

    return render(request, 'accounts/team.html', {
        'page_title': 'Team',
        'members': members,
        'search_query': query,
    })


@login_required
@require_POST
def toggle_theme_view(request):
    """Toggle or set the user's light/dark theme preference and persist it in the DB."""
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    requested = request.POST.get('theme', '').strip()
    if requested in (UserProfile.THEME_LIGHT, UserProfile.THEME_DARK):
        profile.theme_preference = requested
    else:
        profile.theme_preference = (
            UserProfile.THEME_DARK
            if profile.theme_preference == UserProfile.THEME_LIGHT
            else UserProfile.THEME_LIGHT
        )
    profile.save(update_fields=['theme_preference', 'updated_at'])

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'ok': True, 'theme': profile.theme_preference})

    next_url = request.POST.get('next')
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('accounts:settings')
