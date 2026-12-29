"""
Shared helper functions for TaskFlow:
- Project access & RBAC helpers
- Activity logging & smart notifications (including @mentions & overdue alerts)
- Recurring task generator (idempotent, prevents duplicates)
- Default project template seeder
"""

import re
from datetime import timedelta
from django.contrib.auth.models import User
from django.db.models import Q
from django.utils import timezone

from .models import ActivityLog, Notification, Project, ProjectMembership, ProjectTemplate

MENTION_PATTERN = re.compile(r'@([A-Za-z0-9_.+-]+)')

DEFAULT_TEMPLATES = [
    {
        'name': 'Website Development',
        'category': 'Engineering',
        'icon': 'bi-globe2',
        'default_duration_days': 30,
        'description': 'Full lifecycle template for designing, building, testing, and launching a responsive web application.',
        'suggested_tasks': [
            {
                'title': 'Gather requirements & sitemap',
                'description': 'Define pages, user flows, and core feature scope.',
                'priority': 'high', 'start_offset': 0, 'due_offset': 4,
                'subtasks': ['Stakeholder kickoff notes', 'Define sitemap', 'List core user stories'],
            },
            {
                'title': 'Design UI wireframes & mockups',
                'description': 'Create clean desktop and mobile layouts matching brand identity.',
                'priority': 'high', 'start_offset': 4, 'due_offset': 10,
                'subtasks': ['Homepage wireframe', 'Navigation & footer', 'Mobile responsive mockups'],
            },
            {
                'title': 'Set up database & backend models',
                'description': 'Build schema, authentication, and core API/views.',
                'priority': 'high', 'start_offset': 9, 'due_offset': 18,
                'subtasks': ['Database schema', 'Authentication flow', 'Core CRUD views'],
            },
            {
                'title': 'QA testing & browser verification',
                'description': 'Verify responsive layouts, forms, permissions, and edge cases.',
                'priority': 'medium', 'start_offset': 18, 'due_offset': 26,
                'subtasks': ['Cross-browser check', 'Security & permission checks', 'Fix reported bugs'],
            },
            {
                'title': 'Deploy & launch checklist',
                'description': 'Configure production environment, README, and final launch.',
                'priority': 'medium', 'start_offset': 26, 'due_offset': 30,
                'subtasks': ['Environment variables check', 'Run migrations', 'Publish release'],
            },
        ],
    },
    {
        'name': 'Mobile Application Development',
        'category': 'Engineering',
        'icon': 'bi-phone',
        'default_duration_days': 45,
        'description': 'Structured workflow for planning, prototyping, developing, and releasing a mobile app.',
        'suggested_tasks': [
            {
                'title': 'Define app architecture & feature spec',
                'description': 'Document navigation, offline support, and API contracts.',
                'priority': 'high', 'start_offset': 0, 'due_offset': 6,
                'subtasks': ['Screen map', 'API specification', 'State management plan'],
            },
            {
                'title': 'Interactive prototype & design system',
                'description': 'Create mobile UI kit, icons, and onboarding flow.',
                'priority': 'high', 'start_offset': 6, 'due_offset': 14,
                'subtasks': ['Color & typography tokens', 'Onboarding screens', 'Component library'],
            },
            {
                'title': 'Implement core screens & backend sync',
                'description': 'Build authentication, dashboard, and push notifications.',
                'priority': 'high', 'start_offset': 14, 'due_offset': 32,
                'subtasks': ['Login & session handling', 'Core dashboard', 'Push notifications'],
            },
            {
                'title': 'Beta testing & store submission',
                'description': 'Test on real devices and prepare release listing assets.',
                'priority': 'medium', 'start_offset': 32, 'due_offset': 45,
                'subtasks': ['Device QA matrix', 'Store screenshots', 'Release notes'],
            },
        ],
    },
    {
        'name': 'Research Project',
        'category': 'Research',
        'icon': 'bi-journal-text',
        'default_duration_days': 35,
        'description': 'Organize literature reviews, methodology design, data analysis, and final paper drafting.',
        'suggested_tasks': [
            {
                'title': 'Literature review & background study',
                'description': 'Survey existing papers, benchmarks, and open gaps.',
                'priority': 'high', 'start_offset': 0, 'due_offset': 10,
                'subtasks': ['Collect 15+ sources', 'Summarize key findings', 'Identify research gap'],
            },
            {
                'title': 'Design methodology & experiments',
                'description': 'Define hypotheses, datasets, and evaluation metrics.',
                'priority': 'high', 'start_offset': 10, 'due_offset': 18,
                'subtasks': ['Select dataset', 'Define evaluation metrics', 'Document procedure'],
            },
            {
                'title': 'Data collection & analysis',
                'description': 'Execute experiments, validate results, and generate charts.',
                'priority': 'medium', 'start_offset': 18, 'due_offset': 28,
                'subtasks': ['Clean dataset', 'Run analysis scripts', 'Build summary charts'],
            },
            {
                'title': 'Draft & finalize research report',
                'description': 'Compile methodology, findings, references, and presentation deck.',
                'priority': 'medium', 'start_offset': 28, 'due_offset': 35,
                'subtasks': ['Write final draft', 'Proofread citations', 'Prepare slides'],
            },
        ],
    },
    {
        'name': 'Marketing Campaign',
        'category': 'Marketing',
        'icon': 'bi-megaphone',
        'default_duration_days': 21,
        'description': 'Plan messaging, creative assets, multi-channel launch, and campaign analytics review.',
        'suggested_tasks': [
            {
                'title': 'Campaign strategy & target audience',
                'description': 'Define goals, KPIs, messaging pillars, and channels.',
                'priority': 'high', 'start_offset': 0, 'due_offset': 4,
                'subtasks': ['Define target persona', 'Set KPI targets', 'Draft channel calendar'],
            },
            {
                'title': 'Produce creative assets & copy',
                'description': 'Prepare social banners, email copy, and landing page messaging.',
                'priority': 'high', 'start_offset': 4, 'due_offset': 11,
                'subtasks': ['Write email sequence', 'Design social graphics', 'Review brand tone'],
            },
            {
                'title': 'Launch campaign across channels',
                'description': 'Schedule posts, publish emails, and monitor live engagement.',
                'priority': 'medium', 'start_offset': 11, 'due_offset': 16,
                'subtasks': ['Schedule social posts', 'Test tracking links', 'Send launch email'],
            },
            {
                'title': 'Post-campaign analytics report',
                'description': 'Measure conversion rates, click-throughs, and key takeaways.',
                'priority': 'low', 'start_offset': 16, 'due_offset': 21,
                'subtasks': ['Export channel metrics', 'Summarize insights', 'Document next steps'],
            },
        ],
    },
    {
        'name': 'Academic Project',
        'category': 'Education',
        'icon': 'bi-mortarboard',
        'default_duration_days': 28,
        'description': 'Semester or capstone project blueprint covering proposal, implementation, docs, and viva prep.',
        'suggested_tasks': [
            {
                'title': 'Submit project proposal & abstract',
                'description': 'Draft problem statement, objectives, and technology stack.',
                'priority': 'high', 'start_offset': 0, 'due_offset': 5,
                'subtasks': ['Problem statement', 'System objectives', 'Advisor approval'],
            },
            {
                'title': 'System design & ER diagram',
                'description': 'Prepare architecture diagram, database schema, and flowcharts.',
                'priority': 'high', 'start_offset': 5, 'due_offset': 11,
                'subtasks': ['Architecture diagram', 'Database schema', 'UI sketches'],
            },
            {
                'title': 'Build core prototype & testing',
                'description': 'Implement modules, integrate database, and test workflows.',
                'priority': 'high', 'start_offset': 11, 'due_offset': 22,
                'subtasks': ['Implement core modules', 'Test edge cases', 'Capture screenshots'],
            },
            {
                'title': 'Final documentation & presentation',
                'description': 'Complete project report, GitHub repo cleanup, and demo deck.',
                'priority': 'medium', 'start_offset': 22, 'due_offset': 28,
                'subtasks': ['Complete README & report', 'Build presentation slides', 'Practice live demo'],
            },
        ],
    },
]


def ensure_default_templates():
    """Ensure the 5 built-in project templates exist in the database."""
    for item in DEFAULT_TEMPLATES:
        ProjectTemplate.objects.get_or_create(
            name=item['name'],
            defaults={
                'category': item['category'],
                'icon': item['icon'],
                'default_duration_days': item['default_duration_days'],
                'description': item['description'],
                'suggested_tasks': item['suggested_tasks'],
            },
        )


def sync_project_memberships(project=None):
    """Ensure ProjectMembership records exist for project owners and legacy M2M members."""
    qs = [project] if project else Project.objects.prefetch_related('members')
    for proj in qs:
        ProjectMembership.objects.get_or_create(
            project=proj,
            user=proj.owner,
            defaults={'role': ProjectMembership.ROLE_OWNER},
        )
        for member in proj.members.all():
            if member.id != proj.owner_id:
                ProjectMembership.objects.get_or_create(
                    project=proj,
                    user=member,
                    defaults={'role': ProjectMembership.ROLE_MEMBER},
                )


def get_accessible_projects(user):
    """Return a queryset of all projects owned by or shared with the user."""
    return (
        Project.objects.filter(Q(owner=user) | Q(members=user))
        .select_related('owner', 'owner__profile')
        .prefetch_related('members', 'members__profile', 'memberships')
        .distinct()
    )


def log_activity(user, action, description, project=None, task=None):
    """Record an entry in ActivityLog."""
    return ActivityLog.objects.create(
        user=user,
        action=action,
        description=description,
        project=project,
        task=task,
    )


def create_notification(recipient, message, notification_type, related_project=None, related_task=None, actor=None):
    """
    Create a database-backed notification for a user.
    Skips notifying the user who performed the action themselves.
    """
    if not recipient:
        return None
    if actor and recipient.id == actor.id:
        return None
    return Notification.objects.create(
        recipient=recipient,
        message=message[:300],
        notification_type=notification_type,
        related_project=related_project,
        related_task=related_task,
    )


def extract_and_notify_mentions(content, task, actor):
    """Parse @username mentions inside a comment and notify authorized project members."""
    usernames = {match.lower() for match in MENTION_PATTERN.findall(content or '')}
    if not usernames:
        return []
    team_users = task.project.get_team_users()
    actor_name = actor.get_full_name().strip() or actor.username
    mentioned = []
    for member in team_users:
        if member.username.lower() in usernames and member.id != actor.id:
            create_notification(
                recipient=member,
                message=f'{actor_name} mentioned you in a comment on "{task.title}".',
                notification_type=Notification.TYPE_MENTION,
                related_project=task.project,
                related_task=task,
                actor=actor,
            )
            mentioned.append(member)
    return mentioned


def sync_upcoming_deadline_notifications(user):
    """
    Create approaching-deadline AND overdue notifications for tasks assigned
    to the user (deduplicated per task per calendar day).
    """
    from tasks.models import Task

    today = timezone.localdate()
    soon = today + timedelta(days=2)

    # Approaching deadlines (today .. +2 days)
    upcoming_tasks = (
        Task.objects.filter(assigned_to=user, due_date__range=(today, soon))
        .exclude(status=Task.STATUS_COMPLETED)
        .select_related('project')
    )
    for task in upcoming_tasks:
        exists = Notification.objects.filter(
            recipient=user,
            notification_type=Notification.TYPE_DEADLINE,
            related_task=task,
            created_at__date=today,
        ).exists()
        if not exists:
            due_label = 'today' if task.due_date == today else f"on {task.due_date.strftime('%b %d')}"
            Notification.objects.create(
                recipient=user,
                message=f'Deadline approaching: "{task.title}" in {task.project.name} is due {due_label}.',
                notification_type=Notification.TYPE_DEADLINE,
                related_project=task.project,
                related_task=task,
            )

    # Overdue tasks
    overdue_tasks = (
        Task.objects.filter(assigned_to=user, due_date__lt=today)
        .exclude(status=Task.STATUS_COMPLETED)
        .select_related('project')
    )
    for task in overdue_tasks:
        exists = Notification.objects.filter(
            recipient=user,
            notification_type=Notification.TYPE_OVERDUE,
            related_task=task,
            created_at__date=today,
        ).exists()
        if not exists:
            Notification.objects.create(
                recipient=user,
                message=f'Task overdue: "{task.title}" in {task.project.name} was due on {task.due_date.strftime("%b %d")}.',
                notification_type=Notification.TYPE_OVERDUE,
                related_project=task.project,
                related_task=task,
            )


def generate_due_recurring_tasks(project_qs=None):
    """
    Generate next task instances for recurring tasks whose next_recurrence_date <= today.
    Strictly deduplicated so running multiple times on the same day never creates duplicates.
    """
    from tasks.models import Subtask, Task

    today = timezone.localdate()
    qs = Task.objects.exclude(recurrence=Task.RECURRENCE_NONE).filter(
        next_recurrence_date__lte=today
    ).select_related('project', 'assigned_to', 'created_by')
    if project_qs is not None:
        qs = qs.filter(project__in=project_qs)

    created_count = 0
    for task in qs:
        target_due = task.next_recurrence_date
        if not target_due:
            continue

        # Advance parent until next_recurrence_date is strictly in the future
        while target_due <= today:
            already_exists = Task.objects.filter(
                recurrence_parent=task,
                due_date=target_due,
            ).exists()
            if not already_exists:
                span_days = (task.due_date - task.effective_start_date).days if task.start_date else 0
                new_start = target_due - timedelta(days=max(0, span_days)) if task.start_date else None
                new_task = Task.objects.create(
                    title=task.title,
                    description=task.description,
                    project=task.project,
                    assigned_to=task.assigned_to,
                    created_by=task.created_by,
                    priority=task.priority,
                    status=Task.STATUS_TODO,
                    start_date=new_start,
                    due_date=target_due,
                    recurrence=Task.RECURRENCE_NONE,
                    recurrence_parent=task,
                )
                # Copy subtasks as fresh unchecked items
                for sub in task.subtasks.all():
                    Subtask.objects.create(
                        task=new_task,
                        title=sub.title,
                        is_completed=False,
                        created_by=sub.created_by,
                        order=sub.order,
                    )
                log_activity(
                    user=task.created_by,
                    action='recurring_generated',
                    description=f'Recurring task "{new_task.title}" generated for {target_due.strftime("%b %d, %Y")}.',
                    project=task.project,
                    task=new_task,
                )
                if new_task.assigned_to:
                    create_notification(
                        recipient=new_task.assigned_to,
                        message=f'Recurring task generated: "{new_task.title}" due {target_due.strftime("%b %d")}.',
                        notification_type=Notification.TYPE_TASK_ASSIGNED,
                        related_project=task.project,
                        related_task=new_task,
                    )
                created_count += 1
            next_d = task.compute_next_date(target_due)
            if not next_d or next_d <= target_due:
                break
            target_due = next_d

        task.next_recurrence_date = target_due
        task.save(update_fields=['next_recurrence_date', 'updated_at'])

    return created_count
