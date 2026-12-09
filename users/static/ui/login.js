(() => {
  const tabs = document.querySelector("[data-login-tabs]");
  const buttons = [...tabs.querySelectorAll('[role="tab"]')];
  const panels = buttons.map(button => document.getElementById(button.getAttribute("aria-controls")));
  tabs.hidden = false;
  panels.forEach((panel, index) => {
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", buttons[index].id);
  });
  function activate(index, focus = false) {
    buttons.forEach((button, position) => {
      const selected = position === index;
      button.setAttribute("aria-selected", String(selected));
      button.tabIndex = selected ? 0 : -1;
      panels[position].hidden = !selected;
    });
    if (focus) buttons[index].focus();
  }
  buttons.forEach((button, index) => {
    button.addEventListener("click", () => activate(index));
    button.addEventListener("keydown", event => {
      const target = {ArrowRight: 1 - index, ArrowLeft: 1 - index, Home: 0, End: 1}[event.key];
      if (target === undefined) return;
      event.preventDefault();
      activate(target, true);
    });
  });

  const staffForm = document.querySelector("[data-staff-form]");
  const staffButton = staffForm.querySelector('button[type="submit"]');
  const password = staffForm.elements.password;
  const passwordToggle = staffForm.querySelector("[data-password-toggle]");
  const caps = staffForm.querySelector("[data-caps-lock]");
  passwordToggle.hidden = false;
  passwordToggle.addEventListener("click", () => {
    const show = password.type === "password";
    password.type = show ? "text" : "password";
    passwordToggle.setAttribute("aria-pressed", String(show));
    passwordToggle.textContent = show ? "پنهان" : "نمایش";
  });
  ["keydown", "keyup"].forEach(name => password.addEventListener(name, event => {
    caps.hidden = !event.getModifierState("CapsLock");
  }));
  password.addEventListener("blur", () => { caps.hidden = true; });
  const invalid = staffForm.querySelector(".errorlist")?.closest(".ui-login-field")?.querySelector("input");
  (document.querySelector("[data-staff-errors]") || invalid)?.focus();
  staffForm.addEventListener("submit", () => {
    staffButton.disabled = true;
    staffButton.textContent = "در حال ورود…";
  });
  window.addEventListener("pageshow", () => {
    staffButton.disabled = false;
    staffButton.textContent = "ورود";
  });

  const customer = panels[1];
  const requestForm = customer.querySelector("[data-phone-form]");
  const codeForm = customer.querySelector("[data-code-form]");
  const phoneInput = requestForm.elements.phone;
  const codeInput = codeForm.elements.otp;
  const requestButton = requestForm.querySelector('button[type="submit"]');
  const verifyButton = codeForm.querySelector('button[type="submit"]');
  const resend = customer.querySelector("[data-resend]");
  const edit = customer.querySelector("[data-edit-phone]");
  const feedback = customer.querySelector("[data-login-feedback]");
  const phoneRetry = customer.querySelector("[data-phone-retry]");
  const codeRetry = customer.querySelector("[data-code-retry]");
  const retryUntil = new Map();
  const persianNumber = new Intl.NumberFormat("fa-IR");
  let activePhone = "";
  let busy = "";
  let timer;

  function latinDigits(value) {
    return value.replace(/[۰-۹٠-٩]/g, digit => String(digit.charCodeAt(0) & 15));
  }

  function numberEntered() {
    return latinDigits(phoneInput.value).replace(/[\s()-]/g, "");
  }

  function announce(message = "", tone = "") {
    feedback.dataset.tone = tone;
    feedback.textContent = message;
  }

  function refresh() {
    clearTimeout(timer);
    const phone = activePhone || numberEntered();
    const remaining = Math.max(0, Math.ceil(((retryUntil.get(phone) || 0) - Date.now()) / 1000));
    const wait = remaining ? `ارسال مجدد تا ${persianNumber.format(remaining)} ثانیهٔ دیگر` : "";
    phoneRetry.textContent = wait;
    phoneRetry.hidden = !remaining;
    codeRetry.textContent = wait;
    requestButton.disabled = Boolean(busy || remaining);
    resend.disabled = Boolean(busy || remaining);
    verifyButton.disabled = Boolean(busy);
    edit.disabled = Boolean(busy);
    requestButton.textContent = busy === "request" ? "در حال ارسال…" : "دریافت کد پیامکی";
    resend.textContent = busy === "resend" ? "در حال ارسال…" : "ارسال مجدد کد";
    verifyButton.textContent = busy === "verify" ? "در حال بررسی…" : "تأیید کد و ورود";
    if (remaining) timer = setTimeout(refresh, 250);
  }

  async function post(url, form, data) {
    const response = await fetch(url, {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-CSRFToken": form.elements.csrfmiddlewaretoken.value},
      body: JSON.stringify(data),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) throw result;
    return result;
  }

  function setRetry(phone, seconds) {
    retryUntil.set(phone, Date.now() + seconds * 1000);
  }

  async function sendCode(phone, resending) {
    if (busy || (retryUntil.get(phone) || 0) > Date.now()) return;
    busy = resending ? "resend" : "request";
    announce();
    refresh();
    try {
      const result = await post(customer.dataset.otpSend, requestForm, {phone});
      activePhone = phone;
      customer.querySelector("[data-otp-phone]").textContent = phone;
      setRetry(phone, Number(result.retry_in) || 60);
      requestForm.hidden = true;
      codeForm.hidden = false;
      codeInput.value = "";
      codeInput.removeAttribute("aria-invalid");
      if (!customer.hidden) codeInput.focus();
      announce("درخواست کد ثبت شد.", "success");
    } catch (error) {
      if (Number(error.retry_in) > 0) setRetry(phone, Number(error.retry_in));
      announce(error.detail || "دریافت کد ممکن نشد. دوباره تلاش کنید.", "error");
    } finally {
      busy = "";
      refresh();
    }
  }

  phoneInput.addEventListener("input", () => {
    phoneInput.removeAttribute("aria-invalid");
    announce();
    refresh();
  });
  codeInput.addEventListener("input", () => {
    codeInput.value = latinDigits(codeInput.value).replace(/\D/g, "").slice(0, 6);
    codeInput.removeAttribute("aria-invalid");
    announce();
  });
  requestForm.addEventListener("submit", event => {
    event.preventDefault();
    const phone = numberEntered();
    if (!/^\+?\d{10,15}$/.test(phone)) {
      phoneInput.setAttribute("aria-invalid", "true");
      phoneInput.focus();
      announce("شماره موبایل را به‌درستی وارد کنید.", "error");
      return;
    }
    sendCode(phone, false);
  });
  resend.addEventListener("click", () => sendCode(activePhone, true));
  edit.addEventListener("click", () => {
    activePhone = "";
    codeForm.hidden = true;
    requestForm.hidden = false;
    announce();
    refresh();
    phoneInput.focus();
    phoneInput.select();
  });
  codeForm.addEventListener("submit", async event => {
    event.preventDefault();
    if (busy) return;
    const otp = latinDigits(codeInput.value).trim();
    if (!/^\d{6}$/.test(otp)) {
      codeInput.setAttribute("aria-invalid", "true");
      codeInput.focus();
      announce("کد تأیید را با ۶ رقم وارد کنید.", "error");
      return;
    }
    busy = "verify";
    announce();
    refresh();
    try {
      const result = await post(customer.dataset.otpVerify, codeForm, {phone: activePhone, otp});
      window.location.assign(result.next || customer.dataset.otpNext);
    } catch (error) {
      announce(error.detail || "تأیید کد ممکن نشد. دوباره تلاش کنید.", "error");
      if (!customer.hidden) codeInput.focus();
      busy = "";
      refresh();
    }
  });

  const serviceWorker = document.body.dataset.serviceWorker;
  if ("serviceWorker" in navigator && serviceWorker) {
    window.addEventListener("load", () => navigator.serviceWorker.register(serviceWorker).catch(() => {}));
  }
})();
