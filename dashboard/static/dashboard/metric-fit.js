(() => {
  const values = document.querySelectorAll(".dashboard-metrics dd");
  const widths = new WeakMap();

  function fit(value) {
    value.style.removeProperty("font-size");
    const available = value.clientWidth;
    const natural = value.scrollWidth;
    if (available && natural > available) {
      const size = parseFloat(getComputedStyle(value).fontSize);
      const minimum = parseFloat(getComputedStyle(document.documentElement).fontSize) * 0.75;
      value.style.fontSize = `${Math.max(minimum, Math.floor(size * available / natural))}px`;
    }
  }

  const observer = new ResizeObserver(entries => {
    for (const {target, contentRect} of entries) {
      if (widths.get(target) === contentRect.width) continue;
      widths.set(target, contentRect.width);
      fit(target);
    }
  });
  values.forEach(value => observer.observe(value));
  document.fonts.ready.then(() => values.forEach(fit));
})();
