const bulkMessage = document.getElementById("id_message");
const bulkCount = document.getElementById("bulk-character-count");
if (bulkMessage && bulkCount) {
  const count = () => {
    bulkCount.textContent = `${bulkMessage.value.length.toLocaleString("fa-IR")} از ۱٬۰۰۰ نویسه`;
  };
  bulkMessage.addEventListener("input", count);
  count();
}

const bulkProcess = document.getElementById("bulk-process");
if (bulkProcess) {
  const button = bulkProcess.querySelector("button");
  const progress = bulkProcess.querySelector("progress");
  const status = bulkProcess.querySelector("[role=status]");
  const total = Number(bulkProcess.dataset.total);
  let remaining = Number(bulkProcess.dataset.remaining);

  const updateProgress = () => {
    progress.value = total - remaining;
    status.textContent = `${progress.value.toLocaleString("fa-IR")} از ${total.toLocaleString("fa-IR")} پردازش شد`;
  };

  const process = async () => {
    if (button.disabled) return;
    button.disabled = true;
    progress.hidden = false;
    updateProgress();
    try {
      while (remaining > 0) {
        const response = await fetch(bulkProcess.action, {
          method: "POST",
          headers: {Accept: "application/json"},
          body: new FormData(bulkProcess),
        });
        const result = await response.json();
        if (!response.ok && result.error) {
          status.textContent = result.error;
          button.disabled = false;
          return;
        }
        if (!response.ok || !Number.isInteger(result.remaining)) throw new Error();
        remaining = result.remaining;
        updateProgress();
      }
      window.location.replace(bulkProcess.dataset.report);
    } catch {
      status.textContent = "نتیجهٔ درخواست دریافت نشد. برای دیدن آخرین وضعیت، گزارش را به‌روز کنید.";
      button.disabled = false;
    }
  };

  bulkProcess.addEventListener("submit", (event) => {
    event.preventDefault();
    process();
  });
  if (bulkProcess.dataset.auto === "yes") process();
}
