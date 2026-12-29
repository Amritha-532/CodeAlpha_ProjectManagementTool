"""
Forms for tasks, subtasks, comments, manual time entries, and file attachments.
"""

from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from projects.models import Project
from projects.utils import get_accessible_projects
from .models import Comment, Subtask, Task, TaskAttachment, TimeEntry


class TaskForm(forms.ModelForm):
    class Meta:
        model = Task
        fields = [
            'title', 'description', 'project', 'assigned_to',
            'priority', 'status', 'start_date', 'due_date',
            'recurrence', 'dependencies',
        ]
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. Design login page wireframe',
            }),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Describe the task requirements, acceptance criteria, or notes...',
            }),
            'project': forms.Select(attrs={'class': 'form-select', 'id': 'id_task_project'}),
            'assigned_to': forms.Select(attrs={'class': 'form-select', 'id': 'id_task_assignee'}),
            'priority': forms.Select(attrs={'class': 'form-select'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'recurrence': forms.Select(attrs={'class': 'form-select'}),
            'dependencies': forms.SelectMultiple(attrs={'class': 'form-select', 'size': 4}),
        }

    def __init__(self, *args, user=None, selected_project=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

        accessible_projects = get_accessible_projects(user) if user else Project.objects.none()
        self.fields['project'].queryset = accessible_projects
        self.fields['project'].empty_label = 'Select a project...'
        self.fields['assigned_to'].required = False
        self.fields['assigned_to'].empty_label = 'Unassigned'
        self.fields['start_date'].required = False
        self.fields['recurrence'].required = False
        self.fields['dependencies'].required = False

        # Determine target project for assignee and dependency choices
        target_project = selected_project
        if self.data.get('project'):
            try:
                target_project = accessible_projects.filter(pk=int(self.data.get('project'))).first()
            except (ValueError, TypeError):
                target_project = None
        elif self.instance and self.instance.pk:
            target_project = self.instance.project

        if target_project:
            self.fields['assigned_to'].queryset = target_project.get_team_users()
            dep_qs = Task.objects.filter(project=target_project)
            if self.instance and self.instance.pk:
                dep_qs = dep_qs.exclude(pk=self.instance.pk)
            self.fields['dependencies'].queryset = dep_qs
        else:
            self.fields['assigned_to'].queryset = (
                User.objects.filter(
                    Q(owned_projects__in=accessible_projects)
                    | Q(member_projects__in=accessible_projects)
                )
                .distinct()
                .order_by('first_name', 'username')
            )
            self.fields['dependencies'].queryset = Task.objects.filter(project__in=accessible_projects)

        if not self.instance.pk:
            if not self.initial.get('start_date'):
                self.initial['start_date'] = timezone.localdate()
            if not self.initial.get('due_date'):
                self.initial['due_date'] = timezone.localdate()

    def clean_title(self):
        title = self.cleaned_data.get('title', '').strip()
        if not title:
            raise ValidationError('Task title is required.')
        return title

    def clean_recurrence(self):
        return self.cleaned_data.get('recurrence') or Task.RECURRENCE_NONE

    def clean(self):
        cleaned_data = super().clean()
        project = cleaned_data.get('project')
        assigned_to = cleaned_data.get('assigned_to')
        start_date = cleaned_data.get('start_date')
        due_date = cleaned_data.get('due_date')
        dependencies = cleaned_data.get('dependencies')

        if project and self.user and not project.is_accessible_by(self.user):
            self.add_error('project', 'You do not have access to the selected project.')

        if project and assigned_to and not project.is_accessible_by(assigned_to):
            self.add_error('assigned_to', 'Assigned member must belong to the selected project.')

        if start_date and due_date and start_date > due_date:
            self.add_error('due_date', 'Due date cannot be before the start date.')

        if dependencies and self.instance and self.instance.pk:
            for dep in dependencies:
                if dep.project_id != (project.id if project else self.instance.project_id):
                    self.add_error('dependencies', 'Prerequisite tasks must belong to the same project.')
                    break
                if self.instance.would_create_cycle(dep):
                    self.add_error('dependencies', f'Adding "{dep.title}" would create a circular dependency.')
                    break

        return cleaned_data


class SubtaskForm(forms.ModelForm):
    class Meta:
        model = Subtask
        fields = ['title']
        widgets = {
            'title': forms.TextInput(attrs={
                'class': 'form-control form-control-sm',
                'placeholder': 'Add a subtask or checklist item...',
            }),
        }

    def clean_title(self):
        title = self.cleaned_data.get('title', '').strip()
        if not title:
            raise ValidationError('Subtask title cannot be empty.')
        return title


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ['content']
        widgets = {
            'content': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Write a comment... Use @username to mention a teammate.',
            }),
        }
        labels = {'content': ''}

    def clean_content(self):
        content = self.cleaned_data.get('content', '').strip()
        if not content:
            raise ValidationError('Comment cannot be empty.')
        return content


class ManualTimeEntryForm(forms.Form):
    hours = forms.IntegerField(
        min_value=0, max_value=999, initial=0,
        widget=forms.NumberInput(attrs={'class': 'form-control form-control-sm', 'placeholder': 'Hrs'}),
    )
    minutes = forms.IntegerField(
        min_value=0, max_value=59, initial=30,
        widget=forms.NumberInput(attrs={'class': 'form-control form-control-sm', 'placeholder': 'Min'}),
    )
    description = forms.CharField(
        max_length=255, required=False,
        widget=forms.TextInput(attrs={'class': 'form-control form-control-sm', 'placeholder': 'What did you work on?'}),
    )

    def clean(self):
        cleaned = super().clean()
        hrs = cleaned.get('hours') or 0
        mins = cleaned.get('minutes') or 0
        if hrs == 0 and mins == 0:
            raise ValidationError('Enter at least 1 minute of logged time.')
        cleaned['total_seconds'] = (hrs * 3600) + (mins * 60)
        return cleaned


class TaskAttachmentForm(forms.ModelForm):
    class Meta:
        model = TaskAttachment
        fields = ['file']
        widgets = {
            'file': forms.ClearableFileInput(attrs={
                'class': 'form-control form-control-sm',
                'accept': '.pdf,.docx,.xlsx,.png,.jpg,.jpeg',
            }),
        }
