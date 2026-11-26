// Session handling (token + user stored in localStorage) and the shared page header.

const cemfAuth = (() => {
  const KEY = "cemf.session";

  function readSession() {
    try {
      const session = JSON.parse(localStorage.getItem(KEY));
      if (!session || Date.now() >= session.expiresAt) return null;
      return session;
    } catch {
      return null;
    }
  }

  function saveSession(loginResponse) {
    const session = {
      token: loginResponse.access_token,
      user: loginResponse.user,
      expiresAt: Date.now() + loginResponse.expires_in * 1000,
    };
    try {
      localStorage.setItem(KEY, JSON.stringify(session));
    } catch {
      /* storage unavailable (private mode): session lasts for this page only */
    }
    return session;
  }

  function logout({ redirect = true } = {}) {
    try {
      localStorage.removeItem(KEY);
    } catch {
      /* ignore */
    }
    if (redirect) window.location.href = "/index.html";
  }

  return {
    getToken: () => readSession()?.token ?? null,
    getUser: () => readSession()?.user ?? null,
    isLoggedIn: () => readSession() !== null,
    saveSession,
    logout,
  };
})();

window.cemfAuth = cemfAuth;

// Escape text before putting it into HTML (prevents XSS from user-entered content).
function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}
window.escapeHtml = escapeHtml;

// Render the top navigation bar into <header id="site-header">.
function renderHeader() {
  const header = document.getElementById("site-header");
  if (!header) return;
  const user = cemfAuth.getUser();
  const roleLabel = user?.role === "admin" ? "Administrator" : "Student";
  const right = user
    ? `<span class="hidden sm:inline text-sm text-slate-600">${escapeHtml(user.full_name)}
         <span class="ml-1 rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-700">${roleLabel}</span>
       </span>
       <button id="logout-btn" class="rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">Log out</button>`
    : `<a href="/pages/login.html" class="rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">Log in</a>
       <a href="/pages/register.html" class="rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700">Sign up</a>`;

  header.innerHTML = `
    <nav class="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
      <a href="/index.html" class="flex items-center gap-2 font-semibold text-slate-900">
        <span class="grid h-8 w-8 place-items-center rounded-lg bg-indigo-600 text-sm font-bold text-white">C</span>
        <span>CEMF</span>
      </a>
      <div class="flex items-center gap-2">${right}</div>
    </nav>`;
  document.getElementById("logout-btn")?.addEventListener("click", () => cemfAuth.logout());
}

// Show a message in an element with role="alert".
function showAlert(element, message, kind = "error") {
  const styles = {
    error: "border-red-200 bg-red-50 text-red-800",
    success: "border-green-200 bg-green-50 text-green-800",
  };
  element.className = `rounded-lg border px-4 py-3 text-sm ${styles[kind]}`;
  element.textContent = message;
  element.hidden = false;
}
window.showAlert = showAlert;

document.addEventListener("DOMContentLoaded", renderHeader);
