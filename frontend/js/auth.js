// Session handling (token + user stored in localStorage), the shared page header,
// and small UI helpers used by every page.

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

  function writeSession(session) {
    try {
      localStorage.setItem(KEY, JSON.stringify(session));
    } catch {
      /* storage unavailable (private mode): session lasts for this page only */
    }
  }

  function saveSession(loginResponse) {
    const session = {
      token: loginResponse.access_token,
      user: loginResponse.user,
      managedClubs: [],
      expiresAt: Date.now() + loginResponse.expires_in * 1000,
    };
    writeSession(session);
    return session;
  }

  // Reload the profile and the clubs this user organises (club roles can change any time).
  async function refreshProfile() {
    const session = readSession();
    if (!session) return null;
    const me = await window.api.get("club", "/auth/me");
    session.user = { ...session.user, ...me, memberships: undefined };
    session.managedClubs = me.memberships
      .filter((m) => m.status === "accepted" && ["president", "committee_leader"].includes(m.club_role))
      .map((m) => ({ club_id: m.club_id, club_name: m.club_name, club_role: m.club_role }));
    writeSession(session);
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
    isAdmin: () => readSession()?.user?.role === "admin",
    managedClubs: () => readSession()?.managedClubs ?? [],
    canOrganise(clubId) {
      return this.isAdmin() || this.managedClubs().some((c) => c.club_id === Number(clubId));
    },
    // Send visitors to the login page and come back afterwards.
    requireLogin() {
      if (readSession()) return true;
      const next = encodeURIComponent(location.pathname + location.search);
      window.location.replace(`/pages/login.html?next=${next}`);
      return false;
    },
    saveSession,
    refreshProfile,
    logout,
  };
})();

window.cemfAuth = cemfAuth;

// ---------------------------------------------------------------- helpers

// Escape text before putting it into HTML (prevents XSS from user-entered content).
function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

// Dates are stored in UTC by the APIs and shown in the viewer's local time.
function formatDateTime(iso) {
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short", day: "numeric", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit",
  });
}

function formatRange(startIso, endIso) {
  const start = new Date(startIso);
  const end = new Date(endIso);
  const sameDay = start.toDateString() === end.toDateString();
  const endText = sameDay
    ? end.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
    : formatDateTime(endIso);
  return `${formatDateTime(startIso)} – ${endText}`;
}

// <input type="datetime-local"> value (local time, no zone) -> ISO string in UTC.
function localInputToIso(value) {
  return value ? new Date(value).toISOString() : null;
}

// ISO string -> value for <input type="datetime-local"> in local time.
function isoToLocalInput(iso) {
  const d = new Date(iso);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const STATUS_BADGES = {
  draft: "bg-slate-100 text-slate-700 ring-slate-200",
  published: "bg-green-50 text-green-800 ring-green-200",
  cancelled: "bg-red-50 text-red-700 ring-red-200",
  confirmed: "bg-green-50 text-green-800 ring-green-200",
  ended: "bg-slate-100 text-slate-500 ring-slate-200",
};

// Coloured pill for a status; `label` overrides the default text.
function statusBadge(status, label = status.charAt(0).toUpperCase() + status.slice(1)) {
  return `<span class="inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${STATUS_BADGES[status] ?? STATUS_BADGES.draft}">${escapeHtml(label)}</span>`;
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

// ---------------------------------------------------------------- colleges & favorites

// The college list (Clubs page tabs, college pickers), fetched once per page.
let collegesPromise = null;
function loadColleges({ refresh = false } = {}) {
  if (refresh || !collegesPromise) {
    collegesPromise = api.get("club", "/colleges").catch((err) => {
      collegesPromise = null;
      throw err;
    });
  }
  return collegesPromise;
}

// <option>s for a college <select>; the first one means "no college".
function collegeOptions(colleges, selectedId, emptyLabel = "Not set") {
  return [`<option value="">${escapeHtml(emptyLabel)}</option>`]
    .concat(colleges.map((c) => `<option value="${c.id}" ${c.id === selectedId ? "selected" : ""}>${escapeHtml(c.name)}</option>`))
    .join("");
}

// Star toggle for favoriting a club (no membership needed). Pressed = favorite.
function favoriteButton(club, { large = false } = {}) {
  const on = Boolean(club.is_favorite);
  const size = large ? "h-10 w-10" : "h-9 w-9";
  return `<button type="button" data-favorite="${club.id}" aria-pressed="${on}"
      aria-label="Favorite ${escapeHtml(club.name)}" title="${on ? "Remove from favorites" : "Add to favorites"}"
      class="grid ${size} shrink-0 place-items-center rounded-lg ${large ? "border border-slate-300" : ""} hover:bg-slate-100">
      <svg class="h-5 w-5" viewBox="0 0 24 24" aria-hidden="true" stroke-width="1.8" stroke-linejoin="round"
        fill="${on ? "rgb(var(--accent))" : "none"}" stroke="${on ? "rgb(var(--on-accent))" : "rgb(var(--slate-500))"}">
        <path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>
      </svg>
    </button>`;
}

// Toggle a favorite from a star button; returns the new state (or null on error).
async function toggleFavorite(button, alertBox) {
  const clubId = button.dataset.favorite;
  const wasOn = button.getAttribute("aria-pressed") === "true";
  button.disabled = true;
  try {
    const result = wasOn
      ? await api.del("club", `/clubs/${clubId}/favorite`)
      : await api.put("club", `/clubs/${clubId}/favorite`, {});
    const name = button.getAttribute("aria-label").replace(/^Favorite /, "");
    button.outerHTML = favoriteButton({ id: Number(clubId), name, is_favorite: result.is_favorite }, {
      large: button.classList.contains("h-10"),
    });
    return result.is_favorite;
  } catch (err) {
    button.disabled = false;
    if (alertBox) showAlert(alertBox, err.message);
    return null;
  }
}

Object.assign(window, {
  escapeHtml, formatDateTime, formatRange, localInputToIso, isoToLocalInput, statusBadge, showAlert,
  loadColleges, collegeOptions, favoriteButton, toggleFavorite,
});

// ---------------------------------------------------------------- header

// Render the top navigation bar into <header id="site-header">.
function renderHeader() {
  const header = document.getElementById("site-header");
  if (!header) return;
  const user = cemfAuth.getUser();
  // Show the most relevant role: account role for admins, otherwise the highest club role.
  const clubRoles = cemfAuth.managedClubs().map((c) => c.club_role);
  const roleLabel = user?.role === "admin" ? "Administrator"
    : clubRoles.includes("president") ? "Club President"
    : clubRoles.includes("committee_leader") ? "Committee Leader"
    : "Student";

  const links = [];
  if (user) {
    links.push(["Clubs", "/index.html"], ["Events", "/pages/events.html"]);
    if (user.role === "student") links.push(["My tickets", "/pages/my-tickets.html"]);
    if (cemfAuth.isAdmin() || cemfAuth.managedClubs().length) {
      links.push(["Manage events", "/pages/manage-events.html"]);
    }
    if (!cemfAuth.isAdmin() && cemfAuth.managedClubs().some((c) => c.club_role === "president")) {
      links.push(["Manage club", "/pages/manage-club.html"]);
    }
    if (cemfAuth.isAdmin()) links.push(["Admin", "/pages/admin.html"]);
  }
  const current = location.pathname === "/" ? "/index.html" : location.pathname;
  const adminPages = ["/pages/admin-users.html", "/pages/admin-clubs.html", "/pages/admin-resources.html", "/pages/admin-reports.html"];
  const nav = links
    .map(([label, href]) => {
      const active = href === current || (href === "/pages/admin.html" && adminPages.includes(current));
      return `<a href="${href}" ${active ? 'aria-current="page"' : ""}
        class="whitespace-nowrap rounded-lg px-3 py-2 text-sm font-medium ${active ? "bg-accent font-semibold text-on-accent" : "text-slate-700 hover:bg-slate-100"}">${label}</a>`;
    })
    .join("");

  const themeButton = `
    <button id="theme-btn" type="button" class="grid h-9 w-9 place-items-center rounded-lg text-slate-700 hover:bg-slate-100"
      aria-label="Dark mode" aria-pressed="${cemfTheme.current() === "dark"}" title="Switch between light and dark mode">
      <svg class="h-5 w-5 dark:hidden" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>
      <svg class="hidden h-5 w-5 dark:block" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>
    </button>`;

  const right = themeButton + (user
    ? `<span class="hidden text-sm text-slate-600 md:inline">${escapeHtml(user.full_name)}
         <span class="ml-1 rounded-full bg-brand-50 px-2 py-0.5 text-xs font-medium text-brand-700">${roleLabel}</span>
       </span>
       <button id="logout-btn" class="rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">Log out</button>`
    : `<a href="/pages/login.html" class="rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">Log in</a>
       <a href="/pages/register.html" class="rounded-lg bg-brand-600 px-3 py-2 text-sm font-medium text-on-brand hover:bg-brand-700">Sign up</a>`);

  header.innerHTML = `
    <nav class="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
      <a href="/index.html" class="flex shrink-0 items-center rounded-lg" aria-label="CEMF home">
        <img src="/assets/logo.png" alt="CEMF" width="117" height="38" class="h-[38px] w-auto dark:hidden" />
        <img src="/assets/logo-dark.png" alt="CEMF" width="117" height="38" class="hidden h-[38px] w-auto dark:block" />
      </a>
      <div class="order-last -mx-1 flex w-full gap-1 overflow-x-auto sm:order-none sm:mx-0 sm:w-auto">${nav}</div>
      <div class="flex items-center gap-2">${right}</div>
    </nav>`;
  document.getElementById("logout-btn")?.addEventListener("click", () => cemfAuth.logout());
  const themeBtn = document.getElementById("theme-btn");
  themeBtn.addEventListener("click", () => {
    cemfTheme.toggle();
    themeBtn.setAttribute("aria-pressed", String(cemfTheme.current() === "dark"));
  });
}

// ---------------------------------------------------------------- Arabic / English text

// Text written by people (club names, descriptions, comments, answers ...) can be Arabic or
// English. Any element whose own text contains Arabic gets dir="auto", so it reads and
// aligns right-to-left while the English interface around it stays left-to-right. Text
// fields get dir="auto" too, so typing Arabic switches the field to right-to-left.
const RTL_CHARS = /[\u0590-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFF]/;
const TEXT_FIELDS = 'textarea, input:not([type]), input[type="text"], input[type="search"]';

function markBidi(rootNode) {
  if (rootNode.nodeType === Node.TEXT_NODE) {
    const parent = rootNode.parentElement;
    if (!parent || !RTL_CHARS.test(rootNode.data) || parent.hasAttribute("dir")
        || ["HTML", "BODY", "SCRIPT", "STYLE", "TEXTAREA", "OPTION", "TITLE"].includes(parent.tagName)) {
      if (parent && ["OPTION", "TEXTAREA"].includes(parent.tagName) && RTL_CHARS.test(rootNode.data)) {
        parent.setAttribute("dir", "auto");
      }
      return;
    }
    const mixed = [...parent.childNodes].some((n) => n !== rootNode
      && (n.nodeType === Node.ELEMENT_NODE || n.textContent.trim()));
    if (mixed) {
      // Arabic next to an English label ("Activities: ..."): isolate just the Arabic part
      // so its punctuation and word order stay right-to-left inside the English line.
      // Keep surrounding spaces outside the isolate so they stay where they were typed.
      const text = rootNode.data;
      const lead = text.match(/^\s*/)[0];
      const trail = text.slice(lead.length).match(/\s*$/)[0];
      const bdi = document.createElement("bdi");
      bdi.setAttribute("dir", "auto");
      bdi.textContent = text.slice(lead.length, text.length - trail.length);
      const parts = [lead && document.createTextNode(lead), bdi, trail && document.createTextNode(trail)];
      rootNode.replaceWith(...parts.filter(Boolean));
    } else {
      parent.setAttribute("dir", "auto");
    }
    return;
  }
  if (rootNode.nodeType !== Node.ELEMENT_NODE) return;
  if (rootNode.matches(TEXT_FIELDS) && !rootNode.hasAttribute("dir")) rootNode.setAttribute("dir", "auto");
  rootNode.querySelectorAll(TEXT_FIELDS).forEach((f) => f.hasAttribute("dir") || f.setAttribute("dir", "auto"));
  const walker = document.createTreeWalker(rootNode, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => (RTL_CHARS.test(n.data) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP),
  });
  for (let n = walker.nextNode(); n; n = walker.nextNode()) markBidi(n);
}

function installBidiSupport() {
  markBidi(document.body);
  new MutationObserver((records) => {
    for (const r of records) {
      if (r.type === "characterData") markBidi(r.target);
      else r.addedNodes.forEach(markBidi);
    }
  }).observe(document.body, { childList: true, subtree: true, characterData: true });
}

// Accessibility helpers shared by every page: a "skip to content" link for keyboard
// and screen-reader users (the focus outline itself lives in /css/theme.css).
function installAccessibilityHelpers() {
  const style = document.createElement("style");
  style.textContent = `
    #main:focus { outline: none; }
    @media (prefers-reduced-motion: reduce) { * { scroll-behavior: auto !important; transition: none !important; } }`;
  document.head.appendChild(style);
  if (document.getElementById("main")) {
    const skip = document.createElement("a");
    skip.href = "#main";
    skip.textContent = "Skip to main content";
    skip.className = "sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-surface focus:px-4 focus:py-2 focus:font-medium focus:text-brand-700 focus:shadow";
    document.body.prepend(skip);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  installAccessibilityHelpers();
  installBidiSupport();
  renderHeader();
  if (cemfAuth.isLoggedIn()) {
    cemfAuth.refreshProfile().then(renderHeader).catch(() => {});
  }
});
