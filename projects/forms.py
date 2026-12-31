"""Forms for creating/editing projects, role-based memberships, and templates."""

from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from .models import Project, ProjectMembership
from .utils import get_accessible_projects


def known_users(user):
    """Only people who already share a project with this user."""
    if not user:
        return User.objects.none()
    shared = get_accessible_projects(user)
    ids = User.objects.filter(
        models.Q(owned_projects__in=shared) | models.Q(member_projects__in=shared)
    ).values('id')
    return User.objects.filter(id__in=ids, is_active=True)


class ProjectForm(forms.ModelForm):
    members = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}),
        label='Project Members',
        help_text='Select team members who should have access to this project.',
    )

    class Meta:
        model = Project
        fields = ['name', 'description', 'start_date', 'due_date', 'status', 'members']
        widgets = {
            'name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Website Redesign, Mobile App v2',
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Outline the project goals, scope, and deliverables...',
            }),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
        }

    def __init__(self, *args, user=None, allow_members=True, **kwargs):
        self.user = user
        self.allow_members = allow_members
        super().__init__(*args, **kwargs)
        qs = known_users(user).select_related('profile').order_by('first_name', 'username')
        owner_id = self.instance.owner_id if self.instance and self.instance.pk else (user.id if user else None)
        if owner_id:
            qs = qs.exclude(id=owner_id)
        self.fields['members'].queryset = qs

        if not allow_members:
            self.fields['members'].disabled = True
            self.fields['members'].required = False

        if not self.instance.pk and not self.initial.get('start_date'):
            self.initial['start_date'] = timezone.localdate()

    def clean_name(self):
        name = self.cleaned_data.get('name', '').strip()
        if not name:
            raise ValidationError('Project name is required.')
        return name

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get('start_date')
        due_date = cleaned_data.get('due_date')
        if start_date and due_date and due_date < start_date:
            self.add_error('due_date', 'Due date cannot be before the start date.')
        return cleaned_data


class AddMemberForm(forms.Form):
    user = forms.EmailField(
        label="Member's email address",
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'name@example.com'}),
    )
    role = forms.ChoiceField(
        choices=[
            (ProjectMembership.ROLE_MEMBER, 'Team Member'),
            (ProjectMembership.ROLE_MANAGER, 'Project Manager'),
        ],
        initial=ProjectMembership.ROLE_MEMBER,
        required=False,
        label='Role',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    def clean_role(self):
        return self.cleaned_data.get('role') or ProjectMembership.ROLE_MEMBER

    def __init__(self, *args, project=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.project = project

    def clean_user(self):
        email = self.cleaned_data['user']
        member = User.objects.filter(email__iexact=email, is_active=True).first()
        if not member:
            raise ValidationError('No account uses that email address.')
        if member.id == self.project.owner_id or self.project.members.filter(id=member.id).exists():
            raise ValidationError('That person is already in this project.')
        return member


class TemplateCustomizeForm(forms.Form):
    name = forms.CharField(
        max_length=150,
        label='Project Name',
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    description = forms.CharField(
        required=False,
        label='Description',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
    )
    start_date = forms.DateField(
        label='Start Date',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
    )
    due_date = forms.DateField(
        label='Due Date',
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
    )
    members = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(),
        required=False,
        label='Project Members',
        widget=forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = known_users(user).select_related('profile').order_by('first_name', 'username')
        if user:
            qs = qs.exclude(id=user.id)
        self.fields['members'].queryset = qs

    def clean(self):
        cleaned = super().clean()
        sd, dd = cleaned.get('start_date'), cleaned.get('due_date')
        if sd and dd and dd < sd:
            self.add_error('due_date', 'Due date cannot be before the start date.')
        return cleaned
