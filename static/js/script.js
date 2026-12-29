/* ==========================================================================
   TaskFlow Frontend Interactions (Vanilla JS)
   - Responsive sidebar toggle
   - Password visibility toggle
   - Kanban drag-and-drop with CSRF-protected AJAX updates
   - Dynamic project member & dependency dropdowns on Task Create/Edit form
   - Dark / Light theme persistence (DB + localStorage)
   - AJAX subtask checklist toggle
   - Live running timer display
   - Reply / Edit toggles in threaded discussions
   - Auto-dismiss alerts
   ========================================================================== */

document.addEventListener('DOMContentLoaded', () => {
    // 1. Mobile sidebar toggle
    const sidebar = document.getElementById('tfSidebar');
    const backdrop = document.getElementById('tfSidebarBackdrop');
    const toggleBtn = document.getElementById('tfSidebarToggle');

    if (toggleBtn && sidebar && backdrop) {
        const closeSidebar = () => {
            sidebar.classList.remove('open');
            backdrop.classList.remove('show');
        };
        toggleBtn.addEventListener('click', () => {
            sidebar.classList.toggle('open');
            backdrop.classList.toggle('show');
        });
        backdrop.addEventListener('click', closeSidebar);
    }

    // 2. Show / hide password buttons
    document.querySelectorAll('[data-toggle-password]').forEach((btn) => {
        btn.addEventListener('click', () => {
            const targetId = btn.getAttribute('data-toggle-password');
            const input = document.getElementById(targetId);
            const icon = btn.querySelector('i');
            if (!input) return;
            if (input.type === 'password') {
                input.type = 'text';
                if (icon) icon.className = 'bi bi-eye-slash';
            } else {
                input.type = 'password';
                if (icon) icon.className = 'bi bi-eye';
            }
        });
    });

    // 3. Auto-dismiss non-danger flash messages after 5 seconds
    document.querySelectorAll('.tf-auto-dismiss').forEach((alertEl) => {
        setTimeout(() => {
            const bsAlert = bootstrap.Alert.getOrCreateInstance(alertEl);
            bsAlert.close();
        }, 5000);
    });

    // 4. CSRF helper
    function getCookie(name) {
        let cookieValue = null;
        if (document.cookie && document.cookie !== '') {
            const cookies = document.cookie.split(';');
            for (let cookie of cookies) {
                cookie = cookie.trim();
                if (cookie.startsWith(name + '=')) {
                    cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                    break;
                }
            }
        }
        return cookieValue;
    }

    function getCsrfToken() {
        return getCookie('csrftoken') || document.querySelector('meta[name="csrf-token"]')?.content;
    }

    // 5. Light / Dark Theme Toggle (persists in localStorage + Django DB)
    const themeToggleBtn = document.getElementById('tfThemeToggle');
    const syncThemeIcon = (theme) => {
        if (!themeToggleBtn) return;
        const icon = themeToggleBtn.querySelector('i');
        if (icon) {
            icon.className = theme === 'dark' ? 'bi bi-sun' : 'bi bi-moon-stars';
        }
    };
    syncThemeIcon(document.documentElement.getAttribute('data-theme') || 'light');

    if (themeToggleBtn) {
        themeToggleBtn.addEventListener('click', () => {
            const current = document.documentElement.getAttribute('data-theme') || 'light';
            const nextTheme = current === 'dark' ? 'light' : 'dark';
            document.documentElement.setAttribute('data-theme', nextTheme);
            localStorage.setItem('tf_theme', nextTheme);
            syncThemeIcon(nextTheme);

            const toggleUrl = themeToggleBtn.getAttribute('data-url');
            if (toggleUrl) {
                const fd = new FormData();
                fd.append('theme', nextTheme);
                fetch(toggleUrl, {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': getCsrfToken(),
                        'X-Requested-With': 'XMLHttpRequest',
                    },
                    body: fd,
                }).catch(() => {});
            }
        });
    }

    // 6. Kanban Drag and Drop
    const kanbanBoard = document.querySelector('[data-kanban-board]');
    if (kanbanBoard) {
        let draggedCard = null;

        const updateColumnCounts = () => {
            kanbanBoard.querySelectorAll('.tf-kanban-col').forEach((col) => {
                const count = col.querySelectorAll('.tf-task-card').length;
                const badge = col.querySelector('[data-col-count]');
                if (badge) badge.textContent = count;
            });
        };

        const showToast = (message, isError = false) => {
            let container = document.getElementById('tfToastContainer');
            if (!container) {
                container = document.createElement('div');
                container.id = 'tfToastContainer';
                container.className = 'toast-container position-fixed bottom-0 end-0 p-3';
                container.style.zIndex = '1080';
                document.body.appendChild(container);
            }
            const toast = document.createElement('div');
            toast.className = `toast align-items-center text-bg-${isError ? 'danger' : 'success'} border-0 show`;
            toast.innerHTML = `
                <div class="d-flex">
                    <div class="toast-body">${message}</div>
                    <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
                </div>`;
            container.appendChild(toast);
            setTimeout(() => toast.remove(), 3000);
        };

        kanbanBoard.querySelectorAll('.tf-task-card').forEach((card) => {
            card.addEventListener('dragstart', () => {
                draggedCard = card;
                card.classList.add('dragging');
            });
            card.addEventListener('dragend', () => {
                card.classList.remove('dragging');
                kanbanBoard.querySelectorAll('.tf-kanban-col').forEach((c) => c.classList.remove('drag-over'));
                draggedCard = null;
            });
        });

        kanbanBoard.querySelectorAll('.tf-kanban-col').forEach((col) => {
            col.addEventListener('dragover', (e) => {
                e.preventDefault();
                col.classList.add('drag-over');
            });
            col.addEventListener('dragleave', () => col.classList.remove('drag-over'));
            col.addEventListener('drop', (e) => {
                e.preventDefault();
                col.classList.remove('drag-over');
                if (!draggedCard) return;

                const newStatus = col.getAttribute('data-status');
                const oldStatus = draggedCard.getAttribute('data-status');
                const updateUrl = draggedCard.getAttribute('data-status-url');
                const listEl = col.querySelector('.tf-kanban-list');
                const emptyNote = listEl.querySelector('.tf-kanban-empty');

                if (newStatus === oldStatus || !updateUrl) return;

                const formData = new FormData();
                formData.append('status', newStatus);

                const originList = draggedCard.parentElement;
                if (emptyNote) emptyNote.remove();
                listEl.appendChild(draggedCard);
                draggedCard.setAttribute('data-status', newStatus);
                updateColumnCounts();

                fetch(updateUrl, {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': getCsrfToken(),
                        'X-Requested-With': 'XMLHttpRequest',
                    },
                    body: formData,
                })
                    .then((res) => res.json())
                    .then((data) => {
                        if (!data.ok) throw new Error(data.error || 'Update failed');
                        showToast(`Task moved to ${data.status_display}`);
                        const select = draggedCard.querySelector('select[name="status"]');
                        if (select) select.value = newStatus;
                        const progressBar = document.querySelector('[data-project-progress-bar]');
                        const progressLabel = document.querySelector('[data-project-progress-label]');
                        if (progressBar && typeof data.project_progress === 'number') {
                            progressBar.style.width = `${data.project_progress}%`;
                        }
                        if (progressLabel && typeof data.project_progress === 'number') {
                            progressLabel.textContent = `${data.project_progress}%`;
                        }
                    })
                    .catch(() => {
                        originList.appendChild(draggedCard);
                        draggedCard.setAttribute('data-status', oldStatus);
                        updateColumnCounts();
                        showToast('Could not update task status. Please try again.', true);
                    });
            });
        });
    }

    // 7. Dynamic assignee & dependency dropdowns when project changes in Task form
    const projectSelect = document.getElementById('id_task_project');
    const assigneeSelect = document.getElementById('id_task_assignee');
    const depSelect = document.getElementById('id_dependencies');
    if (projectSelect && assigneeSelect) {
        projectSelect.addEventListener('change', () => {
            const projectId = projectSelect.value;
            const currentVal = assigneeSelect.value;
            if (!projectId) return;

            fetch(`/tasks/api/project-members/${projectId}/`)
                .then((res) => (res.ok ? res.json() : Promise.reject()))
                .then((data) => {
                    assigneeSelect.innerHTML = '<option value="">Unassigned</option>';
                    data.members.forEach((member) => {
                        const opt = document.createElement('option');
                        opt.value = member.id;
                        opt.textContent = member.name;
                        if (String(member.id) === String(currentVal)) opt.selected = true;
                        assigneeSelect.appendChild(opt);
                    });
                    if (depSelect && Array.isArray(data.tasks)) {
                        depSelect.innerHTML = '';
                        data.tasks.forEach((t) => {
                            const opt = document.createElement('option');
                            opt.value = t.id;
                            opt.textContent = t.title;
                            depSelect.appendChild(opt);
                        });
                    }
                })
                .catch(() => {});
        });
    }

    // 8. AJAX Subtask Toggle
    document.querySelectorAll('[data-subtask-toggle]').forEach((checkbox) => {
        checkbox.addEventListener('change', () => {
            const url = checkbox.getAttribute('data-url');
            const item = checkbox.closest('.tf-subtask-item');
            fetch(url, {
                method: 'POST',
                headers: {
                    'X-CSRFToken': getCsrfToken(),
                    'X-Requested-With': 'XMLHttpRequest',
                },
            })
                .then((res) => res.json())
                .then((data) => {
                    if (!data.ok) return;
                    if (item) item.classList.toggle('completed', data.is_completed);
                    const label = document.getElementById('tfSubtaskCount');
                    const bar = document.getElementById('tfSubtaskBar');
                    const pct = document.getElementById('tfSubtaskPct');
                    if (label) label.textContent = `${data.completed}/${data.total} completed`;
                    if (bar) bar.style.width = `${data.progress}%`;
                    if (pct) pct.textContent = `${data.progress}%`;
                })
                .catch(() => {});
        });
    });

    // 9. Reply / Edit toggle buttons on Task Discussions & Subtasks
    document.querySelectorAll('[data-toggle-target]').forEach((btn) => {
        btn.addEventListener('click', () => {
            const target = document.getElementById(btn.getAttribute('data-toggle-target'));
            if (target) target.classList.toggle('d-none');
        });
    });

    // 10. Live ticking timer display
    document.querySelectorAll('[data-live-timer]').forEach((el) => {
        let elapsed = parseInt(el.getAttribute('data-elapsed') || '0', 10);
        const isPaused = el.getAttribute('data-paused') === 'true';
        const formatTime = (secs) => {
            const h = Math.floor(secs / 3600);
            const m = Math.floor((secs % 3600) / 60);
            const s = secs % 60;
            const pad = (n) => String(n).padStart(2, '0');
            return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
        };
        el.textContent = formatTime(elapsed);
        if (!isPaused) {
            setInterval(() => {
                elapsed += 1;
                el.textContent = formatTime(elapsed);
            }, 1000);
        }
    });
});
