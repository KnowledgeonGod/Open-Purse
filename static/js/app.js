document.addEventListener("click", async (event) => {
  const passwordToggle = event.target.closest("[data-password-toggle]");
  if (passwordToggle) {
    const passwordInput = document.getElementById(passwordToggle.dataset.passwordToggle);
    if (passwordInput) {
      const isVisible = passwordInput.type === "text";
      passwordInput.type = isVisible ? "password" : "text";
      passwordToggle.textContent = isVisible ? "Show" : "Hide";
      passwordToggle.setAttribute("aria-pressed", String(!isVisible));
    }
    return;
  }

  const button = event.target.closest("[data-copy-target]");
  if (!button) return;

  const input = document.getElementById(button.dataset.copyTarget);
  const status = document.getElementById(button.dataset.copyStatus);
  if (!input) return;

  try {
    await navigator.clipboard.writeText(input.value);
    if (status) status.textContent = "Link copied.";
  } catch (_error) {
    input.focus();
    input.select();
    if (status) status.textContent = "Copy failed. Select and copy the link.";
  }
});

document.addEventListener("submit", (event) => {
  const form = event.target.closest("[data-checking-submit]");
  if (!form) return;
  const button = form.querySelector("button[type='submit'], button:not([type])");
  if (!button) return;
  button.textContent = "Checking your payment…";
  button.disabled = true;
});
