(() => {
  const shell = document.querySelector("[data-navigation]");
  const sidebar = shell?.querySelector("[data-nav-sidebar]");
  if (!sidebar) return;

  const toggle = shell.querySelector("[data-nav-toggle]");
  const close = shell.querySelector("[data-nav-close]");
  const overlay = shell.querySelector("[data-nav-overlay]");
  const workspace = shell.querySelector("[data-nav-workspace]");
  const desktop = window.matchMedia("(min-width: 1000px)");
  const skipLink = document.querySelector(".ui-skip-link");
  let open = false;

  const activeSection = sidebar.querySelector('[aria-current="page"]')?.closest("details");
  if (activeSection) activeSection.open = true;

  function setOpen(next, restoreFocus = false) {
    const wasOpen = open;
    open = next && !desktop.matches;
    shell.toggleAttribute("data-nav-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    overlay.hidden = !open;
    sidebar.inert = !desktop.matches && !open;
    workspace.inert = open;
    if (skipLink) skipLink.inert = open;
    document.body.classList.toggle("ui-drawer-open", open);
    if (open) {
      sidebar.setAttribute("role", "dialog");
      sidebar.setAttribute("aria-modal", "true");
      if (!wasOpen) close.focus();
    } else {
      sidebar.removeAttribute("role");
      sidebar.removeAttribute("aria-modal");
      if (restoreFocus && !desktop.matches) toggle.focus();
    }
  }

  shell.setAttribute("data-nav-enhanced", "");
  setOpen(false);
  desktop.addEventListener("change", () => setOpen(false, sidebar.contains(document.activeElement)));
  toggle.addEventListener("click", () => setOpen(true));
  close.addEventListener("click", () => setOpen(false, true));
  overlay.addEventListener("click", () => setOpen(false, true));
  window.addEventListener("pageshow", () => setOpen(false));
  sidebar.addEventListener("keydown", event => {
    if (!open) return;
    if (event.key === "Escape") {
      event.preventDefault();
      setOpen(false, true);
    }
    if (event.key !== "Tab") return;
    const focusable = [...sidebar.querySelectorAll("a[href], button, summary")]
      .filter(element => element.getClientRects().length);
    const first = focusable[0];
    const last = focusable.at(-1);
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first?.focus();
    }
  });
  sidebar.addEventListener("click", event => {
    const link = event.target.closest("a[href]");
    if (open && link && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) setOpen(false, true);
  });
})();
