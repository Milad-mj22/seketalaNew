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

  const normalizePath = path => path.replace(/\/+$/, "") || "/";
  const currentPath = normalizePath(window.location.pathname);
  const currentLink = [...sidebar.querySelectorAll("nav a[href]")].find(link =>
    link.origin === window.location.origin && normalizePath(link.pathname) === currentPath
  );
  const activeSection = currentLink?.closest("details");
  if (currentLink) {
    currentLink.setAttribute("aria-current", "page");
    const location = shell.querySelector("[data-nav-location]");
    location.textContent = currentLink.textContent.trim();
    location.hidden = false;
    shell.setAttribute("data-nav-location-ready", "");
  }
  if (activeSection) activeSection.open = true;

  const search = sidebar.querySelector("[data-nav-search]");
  const searchField = search?.querySelector("input");
  const empty = sidebar.querySelector("[data-nav-empty]");
  const items = [...sidebar.querySelectorAll(".ui-nav-item")];
  const normalize = value => value.toLocaleLowerCase("fa").replace(/ي/g, "ی")
    .replace(/ك/g, "ک").replace(/[\s\u200c]+/g, " ").trim();
  const originalDisclosures = new Map();
  if (searchField) {
    search.hidden = false;
    searchField.addEventListener("input", () => {
      const terms = normalize(searchField.value).split(" ").filter(Boolean);
      const matches = text => terms.every(term => normalize(text).includes(term));
      let found = false;
      for (const item of items) {
        const details = item.querySelector("details");
        const title = item.querySelector(":scope > a, :scope > details > summary");
        const parentMatch = matches(title?.textContent ?? "");
        const children = [...item.querySelectorAll(".ui-nav-children li")];
        for (const child of children) child.hidden = !parentMatch && !matches(child.textContent);
        const childMatch = children.some(child => !child.hidden);
        item.hidden = !parentMatch && !childMatch;
        found ||= !item.hidden;
        if (!details) continue;
        if (terms.length) {
          if (!originalDisclosures.has(details)) originalDisclosures.set(details, details.open);
          details.open = childMatch;
        } else if (originalDisclosures.has(details)) {
          details.open = originalDisclosures.get(details);
          originalDisclosures.delete(details);
        }
      }
      empty.hidden = found || items.length === 0;
    });
  }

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
    const focusable = [...sidebar.querySelectorAll("a[href], button, summary, input")]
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
