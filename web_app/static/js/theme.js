// Theme Manager (Light Mode default), Lamp Toggle animation, Always-Available
// Hamburger Drawer, Logout Confirmation Modal, and Lucide Password Toggles
(function () {
    const STORAGE_KEY = "lr_theme";

    function getSavedTheme() {
        // Default strictly to Light Mode on first visit (persists manual choice)
        try {
            const saved = localStorage.getItem(STORAGE_KEY);
            if (saved === "dark" || saved === "light") return saved;
        } catch (_e) {}
        return "light";
    }

    function updateLampButtons(theme) {
        const tip = theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode";
        document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
            btn.setAttribute("aria-label", tip);
            btn.setAttribute("title", tip);
            btn.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
        });
    }

    function applyTheme(theme, animateLamp) {
        document.documentElement.setAttribute("data-theme", theme);
        updateLampButtons(theme);
        if (animateLamp && theme === "light") {
            document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
                btn.classList.remove("lamp-switch-on");
                void btn.offsetWidth; // trigger reflow for smooth glow animation
                btn.classList.add("lamp-switch-on");
            });
        }
        window.dispatchEvent(new CustomEvent("themechange", { detail: { theme } }));
    }

    window.LRTheme = {
        get: () => document.documentElement.getAttribute("data-theme") || "light",
        set: (theme) => {
            try {
                localStorage.setItem(STORAGE_KEY, theme);
            } catch (_e) {}
            applyTheme(theme, true);
        },
        toggle: () => {
            const current = document.documentElement.getAttribute("data-theme") || "light";
            window.LRTheme.set(current === "dark" ? "light" : "dark");
        },
    };

    // Lucide Eye / Eye-Off icons (inline SVG, offline-safe)
    const LUCIDE_EYE_SVG =
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        '<path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0"/>' +
        '<circle cx="12" cy="12" r="3"/>' +
        "</svg>";

    const LUCIDE_EYE_OFF_SVG =
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        '<path d="M10.733 5.076a10.744 10.744 0 0 1 11.205 6.575 1 1 0 0 1 0 .696 10.747 10.747 0 0 1-1.444 2.49"/>' +
        '<path d="M14.084 14.158a3 3 0 0 1-4.242-4.242"/>' +
        '<path d="M17.479 17.499a10.75 10.75 0 0 1-15.417-5.151 1 1 0 0 1 0-.696 10.75 10.75 0 0 1 4.446-5.143"/>' +
        '<path d="m2 2 20 20"/>' +
        "</svg>";

    function setPasswordState(input, button, visible) {
        input.type = visible ? "text" : "password";
        button.innerHTML = visible ? LUCIDE_EYE_OFF_SVG : LUCIDE_EYE_SVG;
        const label = visible ? "Hide password" : "Show password";
        button.setAttribute("aria-label", label);
        button.setAttribute("title", label);
        button.setAttribute("aria-pressed", visible ? "true" : "false");
    }

    function initPasswordToggles(root) {
        const scope = root || document;
        scope.querySelectorAll('input[type="password"]').forEach((input) => {
            if (input.dataset.toggleAttached === "true") return;
            input.dataset.toggleAttached = "true";

            const wrapper = document.createElement("div");
            wrapper.className = "password-wrapper";
            input.parentNode.insertBefore(wrapper, input);
            wrapper.appendChild(input);

            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "password-toggle-btn";
            setPasswordState(input, btn, false);

            btn.addEventListener("click", () => {
                const isHidden = input.type === "password";
                setPasswordState(input, btn, isHidden);
                input.focus({ preventScroll: true });
            });

            wrapper.appendChild(btn);
        });
    }

    window.resetPasswordToggles = function (container) {
        if (!container) return;
        container.querySelectorAll(".password-wrapper").forEach((wrapper) => {
            const input = wrapper.querySelector("input");
            const btn = wrapper.querySelector(".password-toggle-btn");
            if (input && btn) setPasswordState(input, btn, false);
        });
    };

    document.addEventListener("DOMContentLoaded", () => {
        applyTheme(getSavedTheme(), false);

        document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
            btn.addEventListener("click", () => window.LRTheme.toggle());
        });

        // Always-available Hamburger Navigation Drawer
        const sidebar = document.getElementById("sidebar");
        const backdrop = document.getElementById("sidebar-backdrop");
        const menuBtn = document.getElementById("menu-toggle");
        const closeDrawerBtn = document.getElementById("drawer-close");

        function openDrawer() {
            if (!sidebar) return;
            sidebar.classList.add("open");
            backdrop?.classList.add("open");
            sidebar.setAttribute("aria-hidden", "false");
            menuBtn?.setAttribute("aria-expanded", "true");
        }

        function closeDrawer() {
            if (!sidebar) return;
            sidebar.classList.remove("open");
            backdrop?.classList.remove("open");
            sidebar.setAttribute("aria-hidden", "true");
            menuBtn?.setAttribute("aria-expanded", "false");
        }

        menuBtn?.addEventListener("click", () => {
            if (sidebar?.classList.contains("open")) closeDrawer();
            else openDrawer();
        });
        closeDrawerBtn?.addEventListener("click", closeDrawer);
        backdrop?.addEventListener("click", closeDrawer);
        sidebar?.querySelectorAll(".nav-link").forEach((link) => {
            link.addEventListener("click", closeDrawer);
        });

        // Logout Confirmation Modal
        const logoutModal = document.getElementById("logout-modal");
        function openLogoutModal() {
            closeDrawer();
            logoutModal?.classList.remove("hidden");
        }
        function closeLogoutModal() {
            logoutModal?.classList.add("hidden");
        }
        document.querySelectorAll("[data-open-logout]").forEach((btn) => {
            btn.addEventListener("click", openLogoutModal);
        });
        document.querySelectorAll("[data-close-logout]").forEach((btn) => {
            btn.addEventListener("click", closeLogoutModal);
        });
        logoutModal?.addEventListener("click", (e) => {
            if (e.target === logoutModal) closeLogoutModal();
        });

        // Global Escape closes drawer or logout modal
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape") {
                if (logoutModal && !logoutModal.classList.contains("hidden")) {
                    closeLogoutModal();
                } else if (sidebar && sidebar.classList.contains("open")) {
                    closeDrawer();
                }
            }
        });

        // Dismissible flash alerts
        document.querySelectorAll(".alert-close").forEach((btn) => {
            btn.addEventListener("click", () => btn.closest(".alert")?.remove());
        });

        // Initialize Lucide password visibility toggles on every password field
        initPasswordToggles();
    });
})();
