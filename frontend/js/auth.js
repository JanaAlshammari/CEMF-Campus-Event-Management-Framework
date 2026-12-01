// Session handling (token + user stored in localStorage), the shared page header,
// and small UI helpers used by every page.

// This file is kept pure ASCII (other characters are written as \uXXXX escapes) so it
// reads correctly whatever charset a web server labels .js files with.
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
      .filter((m) => m.status === "accepted" && ["president", "vice_president", "committee_leader"].includes(m.club_role))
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
  return `${formatDateTime(startIso)} \u2013 ${endText}`;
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

// ---------------------------------------------------------------- people & posts

const CLUB_ROLE_LABELS = {
  president: "President", vice_president: "Vice President", committee_leader: "Committee Leader", member: "Member",
};

function profileHref(userId) {
  return `/pages/profile.html?id=${userId}`;
}

// Round photo, or the first letter of the name when there is no photo.
function avatarHtml(person, size = "h-10 w-10 text-base") {
  const url = person.avatar_url;
  return url
    ? `<img src="${escapeHtml(window.CEMF_CONFIG.services.club + url)}" alt="" class="${size} shrink-0 rounded-full object-cover" />`
    : `<span class="grid ${size} shrink-0 place-items-center rounded-full bg-brand-100 font-semibold text-brand-700" aria-hidden="true">${escapeHtml((person.full_name || "?").charAt(0))}</span>`;
}

// "just now", "5 min ago", "3 h ago", "2 d ago", then the date.
function relativeTime(iso) {
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  if (seconds < 7 * 86400) return `${Math.floor(seconds / 86400)} d ago`;
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

// One club post. `showClub` adds the club name (used on profiles).
function postCard(post, { showClub = false } = {}) {
  const role = post.author.club_role && post.author.club_role !== "member"
    ? ` <span class="whitespace-nowrap rounded-full bg-brand-50 px-2 py-0.5 text-xs font-medium text-brand-700">${CLUB_ROLE_LABELS[post.author.club_role]}</span>` : "";
  const actions = [
    post.can_edit ? `<button type="button" data-edit-post="${post.id}" data-club="${post.club_id}" class="rounded-lg px-2 py-1 text-sm text-brand-700 hover:bg-brand-50">Edit</button>` : "",
    post.can_delete ? `<button type="button" data-delete-post="${post.id}" data-club="${post.club_id}" class="rounded-lg px-2 py-1 text-sm text-red-700 hover:bg-red-50">Delete</button>` : "",
  ].join("");
  return `
    <article id="post-${post.id}" class="rounded-2xl border border-slate-200 bg-surface p-4 shadow-sm">
      <header class="flex flex-wrap items-start gap-x-3 gap-y-1">
        <a href="${profileHref(post.author.id)}" tabindex="-1" aria-hidden="true">${avatarHtml(post.author)}</a>
        <div class="min-w-[10rem] flex-1">
          <p class="text-sm"><a href="${profileHref(post.author.id)}" class="font-semibold hover:underline">${escapeHtml(post.author.full_name)}</a>${role}</p>
          <p class="text-xs text-slate-500">
            ${showClub ? `<a href="/pages/club.html?id=${post.club_id}#posts" class="font-medium text-brand-700 hover:underline">${escapeHtml(post.club_name)}</a> \u00b7 ` : ""}
            <time datetime="${post.created_at}" title="${escapeHtml(formatDateTime(post.created_at))}">${relativeTime(post.created_at)}</time>${post.edited_at ? " \u00b7 edited" : ""}
          </p>
        </div>
        ${actions ? `<div class="ms-auto flex shrink-0 gap-1">${actions}</div>` : ""}
      </header>
      <p class="post-body mt-3 whitespace-pre-line break-words text-slate-800">${escapeHtml(post.body)}</p>
    </article>`;
}

// Edit / delete buttons inside a list rendered with postCard(). `reload` refreshes the list.
function wirePostActions(container, alertBox, reload) {
  container.addEventListener("click", async (e) => {
    const del = e.target.closest("[data-delete-post]");
    const edit = e.target.closest("[data-edit-post]");
    if (del) {
      if (!confirm("Delete this post? This can't be undone.")) return;
      try {
        await api.del("club", `/clubs/${del.dataset.club}/posts/${del.dataset.deletePost}`);
        showAlert(alertBox, "Post deleted.", "success");
        reload();
      } catch (err) {
        showAlert(alertBox, err.message);
      }
    } else if (edit) {
      const card = document.getElementById(`post-${edit.dataset.editPost}`);
      const body = card.querySelector(".post-body");
      if (card.querySelector("form")) return;
      const form = document.createElement("form");
      form.className = "mt-3 space-y-2";
      form.innerHTML = `
        <label class="sr-only" for="edit-${edit.dataset.editPost}">Edit post</label>
        <textarea id="edit-${edit.dataset.editPost}" rows="3" maxlength="2000" class="block w-full rounded-lg border border-slate-300 px-3 py-2"></textarea>
        <div class="flex justify-end gap-2">
          <button type="button" data-cancel class="rounded-lg border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100">Cancel</button>
          <button class="rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-on-brand hover:bg-brand-700">Save</button>
        </div>`;
      const textarea = form.querySelector("textarea");
      textarea.value = body.textContent;
      body.hidden = true;
      body.after(form);
      textarea.focus();
      form.querySelector("[data-cancel]").addEventListener("click", () => { form.remove(); body.hidden = false; });
      form.addEventListener("submit", async (ev) => {
        ev.preventDefault();
        try {
          await api.patch("club", `/clubs/${edit.dataset.club}/posts/${edit.dataset.editPost}`, { body: textarea.value.trim() });
          showAlert(alertBox, "Post updated.", "success");
          reload();
        } catch (err) {
          showAlert(alertBox, err.message);
        }
      });
    }
  });
}

// ---------------------------------------------------------------- announcements

// Official announcements are posted *as the club* (unlike member posts). Public ones are
// for every student; members-only ones are seen by the club's members only.
const ANNOUNCEMENT_KINDS = {
  general: { label: "Announcement", style: "bg-slate-100 text-slate-700" },
  workshop: { label: "Workshop / event", style: "bg-brand-50 text-brand-700" },
  volunteer_call: { label: "Volunteer call", style: "bg-amber-100 text-amber-800" },
};

function audienceBadge(audience) {
  return audience === "members"
    ? `<span class="inline-flex items-center gap-1 whitespace-nowrap rounded-full bg-slate-800 px-2 py-0.5 text-xs font-medium text-white dark:bg-slate-200 dark:text-slate-900" title="Only the club's members can see this"><svg class="h-3 w-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" aria-hidden="true"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>Members only</span>`
    : `<span class="inline-flex items-center gap-1 whitespace-nowrap rounded-full bg-green-50 px-2 py-0.5 text-xs font-medium text-green-800 ring-1 ring-green-200" title="Every student can see this"><svg class="h-3 w-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg>Public</span>`;
}

// One announcement. `showClub` (campus feed) starts the card with the club's logo and
// name, both linking to that club's Announcements tab.
function announcementCard(a, { showClub = false } = {}) {
  const kind = ANNOUNCEMENT_KINDS[a.kind] ?? ANNOUNCEMENT_KINDS.general;
  const clubHref = `/pages/club.html?id=${a.club_id}#announcements`;
  const logo = a.club_logo_url
    ? `<img src="${escapeHtml(window.CEMF_CONFIG.services.club + a.club_logo_url)}" alt="" class="h-9 w-9 shrink-0 rounded-lg object-cover" />`
    : `<span class="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-brand-100 font-semibold text-brand-700" aria-hidden="true">${escapeHtml(a.club_name.charAt(0))}</span>`;
  const actions = a.can_manage
    ? `<div class="ms-auto flex shrink-0 gap-1">
         <button type="button" data-edit-announcement="${a.id}" class="rounded-lg px-2 py-1 text-sm text-brand-700 hover:bg-brand-50">Edit</button>
         <button type="button" data-delete-announcement="${a.id}" data-club="${a.club_id}" class="rounded-lg px-2 py-1 text-sm text-red-700 hover:bg-red-50">Delete</button>
       </div>` : "";
  const clubRow = showClub ? `
      <a href="${clubHref}" class="group mb-3 flex items-center gap-2.5 rounded-lg" title="Open ${escapeHtml(a.club_name)}'s announcements">
        ${logo}
        <span class="min-w-0">
          <span class="block truncate text-sm font-semibold text-brand-700 group-hover:underline">${escapeHtml(a.club_name)}</span>
          ${a.college_short_name ? `<span class="block text-xs text-slate-500">${escapeHtml(a.college_short_name)}</span>` : ""}
        </span>
      </a>` : "";
  return `
    <article id="announcement-${a.id}" class="rounded-2xl border border-slate-200 bg-surface p-5 shadow-sm ${a.audience === "members" ? "border-s-4 border-s-slate-700 dark:border-s-slate-300" : ""}">
      ${clubRow}
      <header class="flex flex-wrap items-start gap-3">
        <div class="min-w-[10rem] flex-1">
          <div class="flex flex-wrap items-center gap-1.5">
            <span class="whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${kind.style}">${kind.label}</span>
            ${audienceBadge(a.audience)}
          </div>
          <h3 class="mt-1.5 font-semibold">${escapeHtml(a.title)}</h3>
          <p class="text-xs text-slate-500">
            <time datetime="${a.created_at}" title="${escapeHtml(formatDateTime(a.created_at))}">${relativeTime(a.created_at)}</time>${a.edited_at ? " \u00b7 edited" : ""}${a.author ? ` \u00b7 by ${escapeHtml(a.author.full_name)}` : ""}
          </p>
        </div>
        ${actions}
      </header>
      <p class="mt-3 whitespace-pre-line break-words text-slate-800">${escapeHtml(a.body)}</p>
      ${a.event_id ? `<a href="/pages/event.html?id=${a.event_id}" class="mt-3 inline-flex items-center gap-1 rounded-lg border border-brand-600 px-3 py-1.5 text-sm font-medium text-brand-700 hover:bg-brand-50">View event &amp; register \u2192</a>` : ""}
    </article>`;
}

// ---------------------------------------------------------------- header badges (bell + messages)

const cemfNotifications = (() => {
  let unread = null;
  let chatUnread = null;
  let timer = null;

  function badge(linkId, countId, count, label) {
    const link = document.getElementById(linkId);
    const el = document.getElementById(countId);
    if (!link || !el) return;
    el.hidden = !count;
    el.textContent = count > 99 ? "99+" : String(count ?? "");
    link.setAttribute("aria-label", count ? `${label}, ${count} unread` : label);
  }

  function paint() {
    badge("bell", "bell-count", unread, "Notifications");
    badge("chat-link", "chat-count", chatUnread, "Messages");
  }

  async function refresh() {
    if (!cemfAuth.isLoggedIn()) return;
    try {
      unread = (await api.get("club", "/notifications/unread-count")).unread_count;
      paint();
    } catch { /* keep the last count */ }
    if (cemfAuth.getUser()?.role !== "student") return;
    try {
      chatUnread = (await api.get("club", "/chat/unread-count")).unread_count;
      paint();
    } catch { /* keep the last count */ }
  }

  // Check again every minute while the tab is visible, and when it becomes visible.
  function start() {
    refresh();
    clearInterval(timer);
    timer = setInterval(() => { if (!document.hidden) refresh(); }, 60000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  }

  return {
    refresh, start, paint,
    set(count) { unread = count; paint(); },
    setChat(count) { chatUnread = count; paint(); },
  };
})();

Object.assign(window, {
  escapeHtml, formatDateTime, formatRange, localInputToIso, isoToLocalInput, statusBadge, showAlert,
  loadColleges, collegeOptions, favoriteButton, toggleFavorite,
  CLUB_ROLE_LABELS, profileHref, avatarHtml, relativeTime, postCard, wirePostActions,
  ANNOUNCEMENT_KINDS, audienceBadge, announcementCard, cemfNotifications,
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
    : clubRoles.includes("vice_president") ? "Vice President"
    : clubRoles.includes("committee_leader") ? "Committee Leader"
    : "Student";

  const links = [];
  if (user) {
    links.push(["Clubs", "/index.html"], ["Announcements", "/pages/announcements.html"], ["Events", "/pages/events.html"]);
    if (user.role === "student") links.push(["My tickets", "/pages/my-tickets.html"]);
    links.push(["My profile", "/pages/profile.html"]);
    if (cemfAuth.isAdmin() || cemfAuth.managedClubs().length) {
      links.push(["Manage events", "/pages/manage-events.html"]);
    }
    // Presidents and vice presidents manage their club; committee leaders review its
    // applications and run their committees there.
    if (!cemfAuth.isAdmin() && cemfAuth.managedClubs().length) {
      links.push(["Manage club", "/pages/manage-club.html"]);
    }
    if (cemfAuth.isAdmin()) links.push(["Admin", "/pages/admin.html"]);
  }
  const current = location.pathname === "/" ? "/index.html" : location.pathname;
  const adminPages = ["/pages/admin-users.html", "/pages/admin-clubs.html", "/pages/admin-resources.html", "/pages/admin-reports.html"];
  const nav = links
    .map(([label, href]) => {
      const ownProfile = current === "/pages/profile.html" && [null, String(user?.id)].includes(new URLSearchParams(location.search).get("id"));
      const active = (href === current && (href !== "/pages/profile.html" || ownProfile))
        || (href === "/pages/admin.html" && adminPages.includes(current));
      return `<a href="${href}" ${active ? 'aria-current="page"' : ""}
        class="whitespace-nowrap rounded-lg px-2.5 py-2 text-sm font-medium ${active ? "bg-accent font-semibold text-on-accent" : "text-slate-700 hover:bg-slate-100"}">${label}</a>`;
    })
    .join("");

  const themeButton = `
    <button id="theme-btn" type="button" class="grid h-9 w-9 place-items-center rounded-lg text-slate-700 hover:bg-slate-100"
      aria-label="Dark mode" aria-pressed="${cemfTheme.current() === "dark"}" title="Switch between light and dark mode">
      <svg class="h-5 w-5 dark:hidden" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>
      <svg class="hidden h-5 w-5 dark:block" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>
    </button>`;

  const bellActive = current === "/pages/notifications.html";
  const bell = user ? `
    <a id="bell" href="/pages/notifications.html" ${bellActive ? 'aria-current="page"' : ""} title="Notifications" aria-label="Notifications"
       class="relative grid h-9 w-9 place-items-center rounded-lg ${bellActive ? "bg-accent text-on-accent" : "text-slate-700 hover:bg-slate-100"}">
      <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>
      <span id="bell-count" class="absolute -right-1 -top-1 min-w-[1.25rem] rounded-full bg-accent px-1 text-center text-[11px] font-bold leading-5 text-on-accent ring-2 ring-surface" aria-hidden="true" hidden></span>
    </a>` : "";

  // Club chat groups (students; admins open a club's groups from its page).
  const chatActive = current === "/pages/messages.html";
  const chat = user?.role === "student" ? `
    <a id="chat-link" href="/pages/messages.html" ${chatActive ? 'aria-current="page"' : ""} title="Messages" aria-label="Messages"
       class="relative grid h-9 w-9 place-items-center rounded-lg ${chatActive ? "bg-accent text-on-accent" : "text-slate-700 hover:bg-slate-100"}">
      <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.9A8 8 0 1 1 21 12z"/><path d="M8.5 11h7M8.5 14.5h4"/></svg>
      <span id="chat-count" class="absolute -right-1 -top-1 min-w-[1.25rem] rounded-full bg-accent px-1 text-center text-[11px] font-bold leading-5 text-on-accent ring-2 ring-surface" aria-hidden="true" hidden></span>
    </a>` : "";

  const right = themeButton + chat + bell + (user
    ? `<a href="/pages/profile.html" class="hidden rounded-lg px-1 text-sm text-slate-600 hover:text-slate-900 hover:underline md:inline" title="${escapeHtml(user.full_name)}: open my profile"><span class="hidden 2xl:inline">${escapeHtml(user.full_name)}</span>
         <span class="whitespace-nowrap rounded-full 2xl:ml-1 bg-brand-50 px-2 py-0.5 text-xs font-medium text-brand-700">${roleLabel}</span>
       </a>
       <button id="logout-btn" title="Log out" class="inline-flex h-9 items-center rounded-lg px-2 text-sm font-medium text-slate-700 hover:bg-slate-100 2xl:px-3">
         <svg class="h-5 w-5 2xl:hidden" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/></svg>
         <span class="sr-only 2xl:not-sr-only">Log out</span>
       </button>`
    : `<a href="/pages/login.html" class="rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">Log in</a>
       <a href="/pages/register.html" class="rounded-lg bg-brand-600 px-3 py-2 text-sm font-medium text-on-brand hover:bg-brand-700">Sign up</a>`);

  header.innerHTML = `
    <nav class="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
      <a href="/index.html" class="flex shrink-0 items-center rounded-lg" aria-label="CEMF home">
        <img src="/assets/logo.png" alt="CEMF" width="117" height="38" class="h-[38px] w-auto dark:hidden" />
        <img src="/assets/logo-dark.png" alt="CEMF" width="117" height="38" class="hidden h-[38px] w-auto dark:block" />
      </a>
      <div class="order-last -mx-1 flex w-full gap-0.5 overflow-x-auto sm:order-none sm:mx-0 sm:w-auto">${nav}</div>
      <div class="flex items-center gap-1 2xl:gap-2">${right}</div>
    </nav>`;
  document.getElementById("logout-btn")?.addEventListener("click", () => cemfAuth.logout());
  cemfNotifications.paint();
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
    cemfNotifications.start();
  }
});
