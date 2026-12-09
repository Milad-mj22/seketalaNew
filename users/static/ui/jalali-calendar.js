(() => {
  const partsFormatter = new Intl.DateTimeFormat("en-US-u-ca-persian-nu-latn", {
    timeZone: "UTC", year: "numeric", month: "numeric", day: "numeric",
  });
  if (partsFormatter.resolvedOptions().calendar !== "persian" || !window.HTMLDialogElement) return;
  if (document.documentElement.hasAttribute("data-ui-calendar")) return;
  document.documentElement.setAttribute("data-ui-calendar", "");

  const dateFormatter = new Intl.DateTimeFormat("fa-IR-u-ca-persian", {
    timeZone: "UTC", year: "numeric", month: "long", day: "numeric",
  });
  const tehranFormatter = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Tehran", year: "numeric", month: "2-digit", day: "2-digit",
  });
  const digits = new Intl.NumberFormat("fa-IR", {useGrouping: false});
  const months = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور", "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"];
  const dayMs = 86_400_000;
  const fields = new Map();
  const selector = 'input[type="date"], input.vDateField';
  let calendar;
  let current;
  let shown;

  function jalaliParts(date) {
    const parts = partsFormatter.formatToParts(date);
    return ["year", "month", "day"].map(type => Number(parts.find(part => part.type === type).value));
  }

  function dateFromISO(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
    const date = new Date(`${value}T00:00:00Z`);
    return Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== value ? null : date;
  }

  function monthStart(year, month) {
    // Search UTC days by their Persian year and month, using Intl as the calendar authority.
    const start = new Date(0);
    start.setUTCFullYear(year + 621, 1, 1);
    let low = start.getTime() / dayMs;
    let high = low + 400;
    const target = year * 12 + month;
    while (low < high) {
      const middle = Math.floor((low + high) / 2);
      const [candidateYear, candidateMonth] = jalaliParts(new Date(middle * dayMs));
      if (candidateYear * 12 + candidateMonth < target) low = middle + 1;
      else high = middle;
    }
    return new Date(low * dayMs);
  }

  function todayISO() {
    const parts = tehranFormatter.formatToParts(new Date());
    return ["year", "month", "day"].map(type => parts.find(part => part.type === type).value).join("-");
  }

  function allowed(input, value) {
    return (!input.min || value >= input.min) && (!input.max || value <= input.max);
  }

  function commit(value) {
    const {input, button} = current;
    input.value = value;
    input.dispatchEvent(new Event("input", {bubbles: true}));
    input.dispatchEvent(new Event("change", {bubbles: true}));
    calendar.close();
    if (button.isConnected) button.focus();
  }

  function shiftMonth(amount) {
    const index = shown.year * 12 + shown.month - 1 + amount;
    const year = Math.floor(index / 12);
    if (year < 1 || year > 9377) return;
    shown = {year, month: index % 12 + 1};
    renderDays();
  }

  function renderDays() {
    const {year, month} = shown;
    const {input} = current;
    calendar.querySelector("[data-year]").value = year;
    calendar.querySelector("[data-month]").value = month;
    calendar.querySelector("[data-heading]").textContent = `${months[month - 1]} ${digits.format(year)}`;
    const start = monthStart(year, month);
    const end = month === 12 ? monthStart(year + 1, 1) : monthStart(year, month + 1);
    const grid = calendar.querySelector("[data-days]");
    grid.replaceChildren();
    for (let blank = 0; blank < (start.getUTCDay() + 1) % 7; blank++) {
      grid.append(document.createElement("span"));
    }
    const today = todayISO();
    for (let epoch = start.getTime(), day = 1; epoch < end.getTime(); epoch += dayMs, day++) {
      const date = new Date(epoch);
      const value = date.toISOString().slice(0, 10);
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = digits.format(day);
      button.disabled = !allowed(input, value);
      button.setAttribute("aria-label", dateFormatter.format(date));
      button.setAttribute("aria-pressed", String(value === input.value));
      if (value === today) button.setAttribute("aria-current", "date");
      button.addEventListener("click", () => commit(value));
      grid.append(button);
    }
    calendar.querySelector("[data-today]").disabled = !allowed(input, today);
    calendar.querySelector("[data-clear]").hidden = input.required;
  }

  function createCalendar() {
    const dialog = document.createElement("dialog");
    dialog.className = "ui-calendar";
    dialog.id = "ui-jalali-calendar";
    dialog.dir = "rtl";
    dialog.setAttribute("aria-labelledby", "ui-calendar-title");
    dialog.innerHTML = `
      <header class="ui-calendar-header">
        <h2 id="ui-calendar-title">انتخاب تاریخ شمسی</h2>
        <button type="button" data-close aria-label="بستن">×</button>
      </header>
      <div class="ui-calendar-controls">
        <button type="button" data-prev aria-label="ماه قبل">›</button>
        <select data-month aria-label="ماه"></select>
        <input type="number" data-year min="1" max="9377" aria-label="سال شمسی">
        <button type="button" data-next aria-label="ماه بعد">‹</button>
      </div>
      <div class="ui-calendar-heading" data-heading aria-live="polite"></div>
      <div class="ui-calendar-week" aria-hidden="true">
        <span>ش</span><span>ی</span><span>د</span><span>س</span><span>چ</span><span>پ</span><span>ج</span>
      </div>
      <div class="ui-calendar-days" data-days aria-label="روزهای ماه"></div>
      <footer class="ui-calendar-footer">
        <button type="button" data-today>امروز</button>
        <button type="button" data-clear>پاک کردن</button>
      </footer>`;
    const monthSelect = dialog.querySelector("[data-month]");
    months.forEach((name, index) => monthSelect.add(new Option(name, index + 1)));
    monthSelect.addEventListener("change", () => {
      shown.month = Number(monthSelect.value);
      renderDays();
    });
    dialog.querySelector("[data-year]").addEventListener("change", event => {
      const year = Number(event.target.value);
      if (Number.isInteger(year) && year >= 1 && year <= 9377) shown.year = year;
      renderDays();
    });
    dialog.querySelector("[data-prev]").addEventListener("click", () => shiftMonth(-1));
    dialog.querySelector("[data-next]").addEventListener("click", () => shiftMonth(1));
    dialog.querySelector("[data-close]").addEventListener("click", () => dialog.close());
    dialog.querySelector("[data-clear]").addEventListener("click", () => commit(""));
    dialog.querySelector("[data-today]").addEventListener("click", () => commit(todayISO()));
    dialog.querySelector("[data-days]").addEventListener("keydown", event => {
      const offset = {ArrowRight: -1, ArrowLeft: 1, ArrowUp: -7, ArrowDown: 7}[event.key];
      if (!offset) return;
      const buttons = Array.from(event.currentTarget.querySelectorAll("button"));
      const candidate = buttons[buttons.indexOf(event.target) + offset];
      if (candidate && !candidate.disabled) candidate.focus();
      event.preventDefault();
    });
    dialog.addEventListener("close", () => {
      if (!dialog.open && current) current.button.setAttribute("aria-expanded", "false");
    });
    document.body.append(dialog);
    return dialog;
  }

  function open(field) {
    if (field.button.disabled) return;
    if (!calendar) calendar = createCalendar();
    if (calendar.open) return;
    current = field;
    const reference = dateFromISO(field.input.value) || dateFromISO(todayISO());
    const [year, month] = jalaliParts(reference);
    // Dates outside the browser calendar's editable range retain their native value.
    shown = {year: Math.max(1, Math.min(9377, year)), month};
    renderDays();
    field.button.setAttribute("aria-expanded", "true");
    calendar.showModal();
    const selected = calendar.querySelector('[aria-pressed="true"]:not(:disabled)');
    (selected || calendar.querySelector("[data-month]")).focus();
  }

  function refresh({input, button, caption, validation}) {
    const date = dateFromISO(input.value);
    button.textContent = date ? dateFormatter.format(date) : "انتخاب تاریخ شمسی";
    button.disabled = input.disabled || input.readOnly;
    button.setAttribute("aria-label", caption ? `${caption}، ${button.textContent}` : button.textContent);
    if (input.validity.valid) {
      validation.hidden = true;
      button.removeAttribute("aria-invalid");
    }
  }

  function enhance(input) {
    if (fields.has(input) || !input.matches(selector)) return;
    if (input.type !== "date" && (input.type !== "text" || (input.value && !dateFromISO(input.value)))) return;
    if (input.closest("template, .empty-form") || input.classList.contains("ui-date-source")) return;
    const caption = input.getAttribute("aria-label") || input.labels?.[0]?.textContent.trim();
    const button = document.createElement("button");
    const validation = document.createElement("span");
    const field = {input, button, validation, caption};
    validation.className = "ui-date-error";
    validation.hidden = true;
    validation.setAttribute("role", "alert");
    button.type = "button";
    button.className = "ui-date-trigger";
    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-controls", "ui-jalali-calendar");
    button.setAttribute("aria-expanded", "false");
    input.after(button, validation);
    input.classList.add("ui-date-source");
    input.tabIndex = -1;
    fields.set(input, field);
    button.addEventListener("click", () => open(field));
    input.addEventListener("click", event => {
      event.preventDefault();
      open(field);
    });
    input.addEventListener("input", () => refresh(field));
    input.addEventListener("change", () => refresh(field));
    input.addEventListener("invalid", event => {
      event.preventDefault();
      validation.textContent = input.validity.valueMissing ? "تاریخ را انتخاب کنید." : "تاریخ انتخاب‌شده معتبر نیست.";
      validation.hidden = false;
      button.setAttribute("aria-invalid", "true");
      if (!input.form || input.form.querySelector(":invalid") === input) button.focus();
    });
    refresh(field);
  }

  document.querySelectorAll(selector).forEach(enhance);
  new MutationObserver(records => {
    for (const record of records) {
      if (record.type === "attributes") {
        const field = fields.get(record.target);
        if (field) refresh(field);
        continue;
      }
      for (const node of record.addedNodes) {
        if (!(node instanceof Element)) continue;
        if (node.matches(selector)) enhance(node);
        node.querySelectorAll(selector).forEach(enhance);
      }
    }
    for (const input of fields.keys()) if (!input.isConnected) fields.delete(input);
  }).observe(document.body, {
    childList: true, subtree: true, attributes: true, attributeFilter: ["value", "disabled", "readonly", "min", "max"],
  });
  document.addEventListener("reset", event => {
    setTimeout(() => {
      for (const field of fields.values()) if (field.input.form === event.target) refresh(field);
    });
  });
  window.addEventListener("pageshow", () => fields.forEach(refresh));
})();
