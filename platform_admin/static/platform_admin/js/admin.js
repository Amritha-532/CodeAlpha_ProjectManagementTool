/* ==========================================================================
   TaskFlow Platform Admin — Interactive Controls
   - Collapsible desktop sidebar (persisted in localStorage)
   - Slide-out mobile drawer navigation
   - Light / Dark theme sync with existing accounts:toggle_theme endpoint
   - Confirmation modal wiring helper
   - Auto-dismiss info/success alerts
   ========================================================================== */

document.addEventListener('DOMContentLoaded', () => {
    const shell = document.getElementById('paShell');
    const desktopToggle = document.getElementById('paSidebarCollapse');
    const mobileToggle = document.getElementById('paMobileMenuBtn');
    const backdrop = document.getElementById('paBackdrop');

    // 1. Desktop sidebar collapse persistence
    if (shell && window.innerWidth >= 992) {
        if (localStorage.getItem('pa_sidebar_collapsed') === '1') {
            shell.classList.add('sidebar-collapsed');
        }
    }

    if (desktopToggle && shell) {
        desktopToggle.addEventListener('click', () => {
            const collapsed = shell.classList.toggle('sidebar-collapsed');
            localStorage.setItem('pa_sidebar_collapsed', collapsed ? '1' : '0');
            // Let Chart.js resize cleanly after sidebar transition
            setTimeout(() => window.dispatchEvent(new Event('resize')), 240);
        });
    }

    // 2. Mobile slide-out drawer
    if (mobileToggle && shell && backdrop) {
        const closeDrawer = () => shell.classList.remove('mobile-nav-open');
        mobileToggle.addEventListener('click', () => shell.classList.toggle('mobile-nav-open'));
        backdrop.addEventListener('click', closeDrawer);
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') closeDrawer();
        });
    }

    // 3. CSRF helper
    function getCookie(name) {
        let value = null;
        if (document.cookie && document.cookie !== '') {
            document.cookie.split(';').forEach((cookie) => {
                const c = cookie.trim();
                if (c.startsWith(name + '=')) {
                    value = decodeURIComponent(c.substring(name.length + 1));
                }
            });
        }
        return value;
    }

    // 4. Light / Dark theme toggle (syncs to existing Django UserProfile preference)
    const themeBtn = document.getElementById('paThemeToggle');
    const updateThemeIcon = (theme) => {
        if (!themeBtn) return;
        const icon = themeBtn.querySelector('i');
        if (icon) icon.className = theme === 'dark' ? 'bi bi-sun' : 'bi bi-moon-stars';
    };
    updateThemeIcon(document.documentElement.getAttribute('data-theme') || 'light');

    if (themeBtn) {
        themeBtn.addEventListener('click', () => {
            const current = document.documentElement.getAttribute('data-theme') || 'light';
            const nextTheme = current === 'dark' ? 'light' : 'dark';
            document.documentElement.setAttribute('data-theme', nextTheme);
            localStorage.setItem('tf_theme', nextTheme);
            updateThemeIcon(nextTheme);

            const url = themeBtn.getAttribute('data-url');
            if (url) {
                const fd = new FormData();
                fd.append('theme', nextTheme);
                fetch(url, {
                    method: 'POST',
                    headers: {
                        'X-CSRFToken': getCookie('csrftoken') || document.querySelector('meta[name="csrf-token"]')?.content,
                        'X-Requested-With': 'XMLHttpRequest',
                    },
                    body: fd,
                }).catch(() => {});
            }

            // Re-style charts if present
            if (typeof window.paRenderCharts === 'function') {
                window.paRenderCharts();
            }
        });
    }

    // 5. Auto-dismiss non-danger alerts
    document.querySelectorAll('.pa-auto-dismiss').forEach((alertEl) => {
        setTimeout(() => {
            if (window.bootstrap) {
                bootstrap.Alert.getOrCreateInstance(alertEl).close();
            }
        }, 5000);
    });
});
