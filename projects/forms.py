"""Forms for creating/editing projects, role-based memberships, and templates."""

from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.utils import timezone
from .models import Project, ProjectMembership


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
        qs = User.objects.filter(is_active=True).select_related('profile').order_by('first_name', 'username')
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
    user = forms.ModelChoiceField(
        queryset=User.objects.none(),
        label='Add Team Member',
        widget=forms.Select(attrs={'class': 'form-select'}),
        empty_label='Select a registered user...',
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
        if project:
            existing_ids = list(project.members.values_list('id', flat=True)) + [project.owner_id]
            self.fields['user'].queryset = (
                User.objects.filter(is_active=True)
                .exclude(id__in=existing_ids)
                .order_by('first_name', 'username')
            )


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
        qs = User.objects.filter(is_active=True).select_related('profile').order_by('first_name', 'username')
        if user:
            qs = qs.exclude(id=user.id)
        self.fields['members'].queryset = qs

    def clean(self):
        cleaned = super().clean()
        sd, dd = cleaned.get('start_date'), cleaned.get('due_date')
        if sd and dd and dd < sd:
            self.add_error('due_date', 'Due date cannot be before the start date.')
        return cleaned
