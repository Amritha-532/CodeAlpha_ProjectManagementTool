# TaskFlow — Project Management Tool

**Plan Better. Work Smarter. Deliver Faster.**

TaskFlow is a full-stack Project and Task Management web application built with **Python, Django, SQLite, Bootstrap 5, HTML5, CSS3, and JavaScript**. Designed for the CodeAlpha Full Stack Development Internship (Project 2), it enables multiple registered users to create projects, manage tasks on a Kanban board or table list, assign team responsibilities, collaborate with comments, track deadlines on a calendar, and monitor real-time progress analytics.

---

## Features

- **User Authentication & Profiles**
  - Split-screen Login (accepts **email or username**, show/hide password, "Remember me")
  - User Registration with duplicate username/email validation and Django password strength checks
  - Password Reset flow (prints reset links to the terminal in local development)
  - Profile management with customizable initials avatar colors, role/title, and bio
  - Account Settings with secure password change and POST-only CSRF-protected logout
- **Dynamic Dashboard**
  - Time-aware greeting and 6 live database-calculated KPI cards (Total Projects, Active Projects, Total Tasks, Completed, Pending, Overdue)
  - Project Overview table with automatic progress bars
  - Interactive Task Statistics doughnut chart (Chart.js)
  - Upcoming Deadlines & Recent Activity feed
- **Project Management**
  - Search, filter by status, sort by deadline, and switch between Grid and List views
  - Create, Edit, and Delete projects (strictly owner-only for edit/delete and member management)
  - Dedicated Project Workspace with **Overview**, **Board**, **List**, and **Members** tabs
  - Automatic project progress percentage calculated from completed tasks
- **Task Management & Kanban Board**
  - Three-column Kanban Board (**To Do**, **In Progress**, **Completed**)
  - Working status dropdown controls **and** progressive drag-and-drop with CSRF-protected AJAX updates
  - Paginated Task List view with search, project/status/priority filters, and sorting
  - Dynamic assignee dropdown (AJAX) ensuring tasks can only be assigned to members of the selected project
  - Task Details page with threaded comments, activity timeline, quick status update, and delete confirmation modal
- **My Tasks & Monthly Calendar**
  - Personal **My Tasks** workspace filtered into All, Today, Upcoming, Overdue, and Completed tabs
  - Real database-backed **Monthly Calendar** with priority indicators and clickable task links
- **Team Directory & Notification Centre**
  - Team page scoped strictly to collaborators in projects accessible to the logged-in user
  - Database-backed Notifications for task assignments, comments, status updates, member invites, and approaching deadlines
  - Global top-bar search across accessible projects and tasks
- **Security & Access Control**
  - Django ORM parameterized queries, CSRF protection on every state-changing form/endpoint
  - Server-side view permission checks returning HTTP `403` for unauthorized project/task access
  - Environment-based configuration via `.env` (never commit secrets)

---

## Technologies Used

- **Backend:** Python 3.14, Django 6.1, `python-dotenv`
- **Database:** SQLite 3
- **Frontend:** HTML5, CSS3, Vanilla JavaScript, Bootstrap 5.3, Bootstrap Icons, Chart.js, Google Fonts (`Inter`)
- **Testing:** Django `TestCase` framework

---

## Project Folder Structure

```text
project_management_tool/
├── manage.py
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
├── project_manager/        # Django project configuration (settings, urls, wsgi, asgi)
├── accounts/               # Auth, registration, profile, settings, team directory
├── projects/               # Dashboard, projects CRUD, activity logs, notifications, seed command
├── tasks/                  # Tasks CRUD, Kanban board, list, My Tasks, calendar, comments
├── templates/              # Shared layouts (base, auth_base, sidebar, navbar, messages, includes)
└── static/
    ├── css/style.css       # TaskFlow design system & responsive styles
    └── js/script.js        # Sidebar toggle, password toggle, Kanban drag-and-drop, dynamic forms
```

---

## Installation & Setup

### 1. Clone the repository
```bash
git clone <your-repo-url>
cd project_management_tool
```

### 2. Create and activate a virtual environment
**Windows (PowerShell):**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```
**macOS / Linux:**
```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure environment variables
Copy `.env.example` to `.env` and set a strong `SECRET_KEY`:
**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```
**macOS / Linux:**
```bash
cp .env.example .env
```

### 5. Apply database migrations
```bash
python manage.py migrate
```

### 6. (Optional) Create a superuser for Django Admin
```bash
python manage.py createsuperuser
```

### 7. (Optional) Load sample demo data for presentation
```bash
python manage.py seed_demo
```
Demo accounts created (password for all three: `DemoUser@2026`):
- `demo_pm` (Project Manager)
- `demo_dev` (Full Stack Developer)
- `demo_design` (UI/UX Designer)

### 8. Run the development server
```bash
python manage.py runserver
```
Open `http://127.0.0.1:8000/` in your browser.

---

## Running Automated Tests

```bash
python manage.py test
```

The test suite covers authentication, duplicate/weak password validation, project CRUD and owner permissions, task assignment validation, AJAX Kanban status updates, comments, notifications, My Tasks filters, calendar rendering, dashboard calculations, and unauthorized access (`403`) checks.

---

## Screenshots

_Add screenshots of your running TaskFlow pages before final GitHub submission:_
- Login & Registration (`docs/screenshots/login.png`)
- Dashboard (`docs/screenshots/dashboard.png`)
- Project Details & Kanban Board (`docs/screenshots/kanban.png`)
- Calendar & My Tasks (`docs/screenshots/calendar.png`)

---

## Future Enhancements

- Real-time notifications and board updates via Django Channels / WebSockets
- File attachments on tasks and comments
- Subtasks and checklists with nested progress tracking
- Export project reports to CSV or PDF
- Email reminders via SMTP (SendGrid / Gmail App Password)
- Dark mode theme toggle

---

Developed as **Project 2** for the **CodeAlpha Full Stack Development Internship**.
