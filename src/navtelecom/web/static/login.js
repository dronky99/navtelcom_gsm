"use strict";
document.getElementById("login-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const form = ev.target;
  const err = document.getElementById("login-error");
  const btn = form.querySelector("button");
  err.hidden = true;
  btn.disabled = true;
  try {
    const r = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Requested-With": "navtelecom" },
      body: JSON.stringify({ username: form.username.value.trim(), password: form.password.value }),
    });
    if (r.ok) { location.href = "/"; return; }
    const data = await r.json().catch(() => ({}));
    err.textContent = data.error || "Ошибка входа";
    err.hidden = false;
  } catch (e) {
    err.textContent = "Сервер недоступен";
    err.hidden = false;
  } finally {
    btn.disabled = false;
  }
});
