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
// Inside Arabic text a browser draws "2026-2027" as "2027-2026". Wrap year ranges in a
// left-to-right isolate so they keep their reading order (works in text and <option>).
function ltrYears(text) {
  return String(text ?? "").replace(/\d{2,4}\s*[-\u2013/]\s*\d{2,4}/g, (m) => `\u2066${m}\u2069`);
}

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

// ---------------------------------------------------------------- club application window

// "Mon, 7 Dec, 16:00" in the viewer's time zone.
function shortDateTime(iso) {
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

// Whether a club takes membership applications now, as text: { status, label, detail }.
// Clubs without a window are always open (label "" so cards stay uncluttered).
function applicationsInfo(club) {
  const start = club.registration_start;
  const end = club.registration_end;
  if (club.applications_status === "not_open_yet") {
    return { status: "upcoming", label: "Applications open soon", detail: `Applications open ${shortDateTime(start)}` };
  }
  if (club.applications_status === "closed") {
    return { status: "closed", label: "Applications closed", detail: `Applications closed ${shortDateTime(end)}` };
  }
  if (end) return { status: "open", label: "Applications open", detail: `Apply by ${shortDateTime(end)}` };
  if (start) return { status: "open", label: "Applications open", detail: `Open since ${shortDateTime(start)}` };
  return { status: "open", label: "", detail: "" };
}

const APPLICATION_BADGE_STYLES = {
  open: "bg-green-100 text-green-800",
  upcoming: "bg-amber-100 text-amber-800",
  closed: "bg-slate-200 text-slate-700",
};

// "Applications open \u00b7 Apply by Fri, 6 Dec, 13:00" (nothing for clubs without a window).
function applicationsBadge(club, { withDetail = true } = {}) {
  const info = applicationsInfo(club);
  if (!info.label) return "";
  return `<span class="inline-flex max-w-full items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${APPLICATION_BADGE_STYLES[info.status]}" title="${escapeHtml(info.detail)}">
    <span class="truncate">${info.label}${withDetail && info.detail ? ` \u00b7 ${escapeHtml(info.detail.replace(/^Applications (open|closed) /, ""))}` : ""}</span></span>`;
}

// ---------------------------------------------------------------- suggestion box

const SUGGESTION_CATEGORIES = {
  event_idea: { label: "Event or workshop idea", hint: "Something you'd like a club to organise" },
  interest_team: { label: "Team around an interest", hint: "Find students who share a hobby or goal" },
  new_club: { label: "New club", hint: "A club that doesn't exist yet" },
  site_improvement: { label: "Site improvement", hint: "Make CEMF easier or better" },
  other: { label: "Something else", hint: "Any other idea" },
};

const SUGGESTION_STATUSES = {
  new: { label: "New", style: "bg-amber-100 text-amber-800" },
  under_review: { label: "Under review", style: "bg-sky-100 text-sky-800" },
  planned: { label: "Planned", style: "bg-brand-100 text-brand-800" },
  done: { label: "Done", style: "bg-green-100 text-green-800" },
  declined: { label: "Not planned", style: "bg-slate-200 text-slate-700" },
};

function suggestionStatusBadge(status) {
  const s = SUGGESTION_STATUSES[status] ?? { label: status, style: "bg-slate-100 text-slate-700" };
  return `<span class="inline-flex shrink-0 items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${s.style}">${s.label}</span>`;
}

// ---------------------------------------------------------------- volunteering

// "3 h", "2.5 h"
function hoursText(hours) {
  return `${Number(hours).toLocaleString(undefined, { maximumFractionDigits: 1 })} h`;
}

// Badge for volunteering events (organisers set the hours each volunteer is credited with).
function volunteerBadge(event) {
  if (event.volunteer_hours == null) return "";
  return `<span class="inline-flex items-center gap-1 whitespace-nowrap rounded-full bg-emerald-100 px-2 py-0.5 text-xs font-medium text-emerald-800" title="Volunteers who check in are credited with ${hoursText(event.volunteer_hours)}">
    <svg class="h-3.5 w-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 14c1.5-1.5 3-3.2 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.8 0-3 .5-4.5 2-1.5-1.5-2.7-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4 3 5.5l7 7z"/></svg>
    Volunteering \u00b7 ${hoursText(event.volunteer_hours)}</span>`;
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
  hoursText, volunteerBadge, shortDateTime, applicationsInfo, applicationsBadge,
  SUGGESTION_CATEGORIES, SUGGESTION_STATUSES, suggestionStatusBadge,
});

// ---------------------------------------------------------------- header

// Pages that belong to each top-level section (the section's nav item is highlighted on them).
const NAV_SECTIONS = {
  clubs: ["/index.html", "/pages/club.html", "/pages/apply.html"],
  announcements: ["/pages/announcements.html"],
  events: ["/pages/events.html", "/pages/my-tickets.html", "/pages/event.html", "/pages/feedback.html"],
  manage: ["/pages/manage-club.html", "/pages/manage-events.html", "/pages/resources.html",
    "/pages/check-in.html", "/pages/club-feedback.html"],
  admin: ["/pages/admin.html", "/pages/admin-users.html", "/pages/admin-clubs.html",
    "/pages/admin-resources.html", "/pages/admin-reports.html", "/pages/admin-volunteers.html",
    "/pages/admin-suggestions.html"],
  about: ["/pages/about.html"],
};

// Club and event management, grouped under one "Manage" item.
const MANAGE_PAGES = [
  ["Manage club", "/pages/manage-club.html", "Profile, applications, members and committees"],
  ["Manage events", "/pages/manage-events.html", "Create, publish and run your club's events"],
];

function currentPath() {
  return location.pathname === "/" ? "/index.html" : location.pathname;
}

function canManage() {
  return cemfAuth.isAdmin() || cemfAuth.managedClubs().length > 0;
}

const NAV_LINK = "whitespace-nowrap rounded-lg px-3 py-2 text-sm font-medium";
const navLinkClass = (active) => `${NAV_LINK} ${active ? "bg-accent font-semibold text-on-accent" : "text-slate-700 hover:bg-slate-100"}`;

// Render the top navigation bar into <header id="site-header">.
function renderHeader() {
  const header = document.getElementById("site-header");
  if (!header) return;
  const user = cemfAuth.getUser();
  const current = currentPath();
  const inSection = (key) => NAV_SECTIONS[key].includes(current);
  const link = (label, href, key) => `<a href="${href}" ${inSection(key) ? 'aria-current="page"' : ""} class="${navLinkClass(inSection(key))}">${label}</a>`;

  // About Us (vision and mission, in English and Arabic) comes first, for everyone.
  let nav = link("About Us", "/pages/about.html", "about");
  if (user) {
    nav += link("Clubs", "/index.html", "clubs")
      + link("Announcements", "/pages/announcements.html", "announcements")
      + link("Events", "/pages/events.html", "events");
    if (canManage()) {
      const active = inSection("manage");
      nav += `
        <div class="relative" id="manage-nav">
          <button id="manage-btn" type="button" aria-expanded="false" aria-controls="manage-menu"
            class="${navLinkClass(active)} inline-flex items-center gap-1" ${active ? 'aria-current="true"' : ""}>
            Manage
            <svg class="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
          </button>
          <div id="manage-menu" hidden class="absolute left-0 top-full z-40 mt-1 w-72 rounded-xl border border-slate-200 bg-surface p-1 shadow-lg">
            ${MANAGE_PAGES.map(([label, href, hint]) => `
              <a href="${href}" ${current === href ? 'aria-current="page"' : ""} data-keep-club
                 class="block rounded-lg px-3 py-2 ${current === href ? "bg-brand-50" : "hover:bg-slate-100"}">
                <span class="block text-sm font-semibold text-slate-900">${label}</span>
                <span class="block text-xs text-slate-500">${hint}</span>
              </a>`).join("")}
          </div>
        </div>`;
    }
    if (cemfAuth.isAdmin()) nav += link("Admin", "/pages/admin.html", "admin");
  } else {
    nav += link("Clubs", "/index.html", "clubs");
  }

  const themeButton = `
    <button id="theme-btn" type="button" class="grid h-9 w-8 place-items-center sm:w-9 rounded-lg text-slate-700 hover:bg-slate-100"
      aria-label="Dark mode" aria-pressed="${cemfTheme.current() === "dark"}" title="Switch between light and dark mode">
      <svg class="h-5 w-5 dark:hidden" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>
      <svg class="hidden h-5 w-5 dark:block" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>
    </button>`;

  const iconLink = (id, href, label, svg, countId) => {
    const active = current === href;
    return `
      <a id="${id}" href="${href}" ${active ? 'aria-current="page"' : ""} title="${label}" aria-label="${label}"
         class="relative grid h-9 w-8 place-items-center sm:w-9 rounded-lg ${active ? "bg-accent text-on-accent" : "text-slate-700 hover:bg-slate-100"}">
        ${svg}
        <span id="${countId}" class="absolute -right-1 -top-1 min-w-[1.25rem] rounded-full bg-accent px-1 text-center text-[11px] font-bold leading-5 text-on-accent ring-2 ring-surface" aria-hidden="true" hidden></span>
      </a>`;
  };
  const bell = user ? iconLink("bell", "/pages/notifications.html", "Notifications",
    '<svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>',
    "bell-count") : "";
  // Club chat groups (students; admins open a club's groups from its page).
  const chat = user?.role === "student" ? iconLink("chat-link", "/pages/messages.html", "Messages",
    '<svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.9A8 8 0 1 1 21 12z"/><path d="M8.5 11h7M8.5 14.5h4"/></svg>',
    "chat-count") : "";

  // The user's name opens their own profile (account details, volunteer hours, editing).
  const ownProfile = current === "/pages/profile.html"
    && [null, String(user?.id)].includes(new URLSearchParams(location.search).get("id"));
  const right = themeButton + chat + bell + (user
    ? `<a href="/pages/profile.html" ${ownProfile ? 'aria-current="page"' : ""} title="Open my profile" aria-label="My profile: ${escapeHtml(user.full_name)}"
          class="flex items-center gap-2 rounded-full py-1 pl-1 pr-1 sm:ml-1 sm:pr-3 ${ownProfile ? "bg-accent text-on-accent" : "text-slate-800 hover:bg-slate-100"}">
         ${avatarHtml(user, "h-7 w-7 text-xs")}
         <span class="hidden max-w-[10rem] truncate text-sm font-medium sm:inline">${escapeHtml(user.full_name)}</span>
       </a>
       <button id="logout-btn" type="button" title="Log out" class="grid h-9 w-8 place-items-center sm:w-9 rounded-lg text-slate-700 hover:bg-slate-100">
         <svg class="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/></svg>
         <span class="sr-only">Log out</span>
       </button>`
    : `<a href="/pages/login.html" class="rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">Log in</a>
       <a href="/pages/register.html" class="rounded-lg bg-brand-600 px-3 py-2 text-sm font-medium text-on-brand hover:bg-brand-700">Sign up</a>`);

  header.innerHTML = `
    <nav class="mx-auto flex max-w-6xl flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3 md:gap-x-6" aria-label="Main">
      <a href="/index.html" class="flex shrink-0 items-center rounded-lg" aria-label="CEMF home">
        <img src="/assets/logo.png" alt="CEMF" width="117" height="38" class="h-[38px] w-auto dark:hidden" />
        <img src="/assets/logo-dark.png" alt="CEMF" width="117" height="38" class="hidden h-[38px] w-auto dark:block" />
      </a>
      <div class="order-last -mx-1 flex w-full flex-wrap gap-0.5 md:order-none md:mx-0 md:w-auto">${nav}</div>
      <div class="ml-auto flex items-center gap-0.5 sm:gap-1">${right}</div>
    </nav>`;
  document.getElementById("logout-btn")?.addEventListener("click", () => cemfAuth.logout());
  cemfNotifications.paint();
  const themeBtn = document.getElementById("theme-btn");
  themeBtn.addEventListener("click", () => {
    cemfTheme.toggle();
    themeBtn.setAttribute("aria-pressed", String(cemfTheme.current() === "dark"));
  });
  wireManageMenu();
  if (!header.dataset.wired) {
    header.dataset.wired = "1";
    keepClubOnLinks(header);
  }
}

// The "Manage" item opens a small menu: Manage club / Manage events.
function wireManageMenu() {
  const wrap = document.getElementById("manage-nav");
  if (!wrap) return;
  const button = document.getElementById("manage-btn");
  const menu = document.getElementById("manage-menu");
  const setOpen = (open) => {
    menu.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
  };
  button.addEventListener("click", () => {
    setOpen(menu.hidden);
    if (!menu.hidden) menu.querySelector("a")?.focus();
  });
  wrap.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !menu.hidden) {
      setOpen(false);
      button.focus();
    }
  });
  wrap.addEventListener("focusout", (e) => {
    if (!wrap.contains(e.relatedTarget)) setOpen(false);
  });
  document.addEventListener("click", (e) => {
    if (!wrap.contains(e.target)) setOpen(false);
  });
}

// Links marked data-keep-club open the other management page on the same club.
function keepClubOnLinks(root) {
  root.addEventListener("click", (e) => {
    const a = e.target.closest("a[data-keep-club]");
    if (!a) return;
    const select = document.getElementById("club-select");
    const club = (NAV_SECTIONS.manage.includes(currentPath()) && select?.value)
      || new URLSearchParams(location.search).get("club_id");
    if (club) a.href = `${a.getAttribute("href").split("?")[0]}?club_id=${encodeURIComponent(club)}`;
  });
}

// ---------------------------------------------------------------- section tabs

// Tabs at the top of a section's pages: <div id="section-tabs" data-section="events">.
// Events: Browse events / My tickets. Manage: Manage club / Manage events.
// Reports (admins): Feedback reports / Volunteer reports.
function renderSectionTabs() {
  const box = document.getElementById("section-tabs");
  if (!box || !cemfAuth.isLoggedIn()) return;
  const current = currentPath();
  let label;
  let tabs;
  if (box.dataset.section === "events") {
    label = "Events";
    tabs = [["Browse events", "/pages/events.html"]];
    if (cemfAuth.getUser()?.role === "student") tabs.push(["My tickets", "/pages/my-tickets.html"]);
  } else if (box.dataset.section === "manage") {
    label = "Club management";
    tabs = canManage() ? MANAGE_PAGES : [];
  } else if (box.dataset.section === "reports") {
    label = "Reports";
    tabs = cemfAuth.isAdmin()
      ? [["Feedback reports", "/pages/admin-reports.html"], ["Volunteer reports", "/pages/admin-volunteers.html"]]
      : [];
  }
  if (!tabs || tabs.length < 2) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.innerHTML = `
    <nav aria-label="${label}" class="flex flex-wrap gap-x-1 border-b border-slate-200">
      ${tabs.map(([text, href]) => {
        const active = href === current;
        return `<a href="${href}" ${active ? 'aria-current="page"' : ""} ${box.dataset.section === "manage" ? "data-keep-club" : ""}
          class="-mb-px whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium ${active ? "border-brand-600 text-brand-700" : "border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900"}">${text}</a>`;
      }).join("")}
    </nav>`;
  if (!box.dataset.wired) {
    box.dataset.wired = "1";
    keepClubOnLinks(box);
  }
}

// ---------------------------------------------------------------- footer

// A small footer with the About CEMF link (keeps the top bar uncluttered).
function renderFooter() {
  if (!document.getElementById("site-header") || document.getElementById("site-footer")
      || document.body.hasAttribute("data-no-footer")) return;
  const footer = document.createElement("footer");
  footer.id = "site-footer";
  footer.dir = "ltr";  // stays left-to-right on Arabic pages
  footer.className = "mt-16 border-t border-slate-200 bg-surface";
  footer.innerHTML = `
    <div class="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-6 text-sm text-slate-500">
      <p>CEMF \u00b7 Campus Event Management Framework</p>
      <nav aria-label="Footer" class="flex flex-wrap gap-x-5 gap-y-1">
        <a href="/pages/about.html" class="font-medium text-slate-700 hover:text-slate-900 hover:underline">About Us</a>
        <a href="/pages/about.html#vision" class="hover:text-slate-900 hover:underline">Vision &amp; mission</a>
        <a href="/index.html" class="hover:text-slate-900 hover:underline">Clubs</a>
        ${cemfAuth.isLoggedIn() ? '<a href="/pages/events.html" class="hover:text-slate-900 hover:underline">Events</a>' : ""}
        ${cemfAuth.getUser()?.role === "student" ? '<a href="/pages/suggestions.html" class="hover:text-slate-900 hover:underline">Send a suggestion</a>' : ""}
        ${cemfAuth.isAdmin() ? '<a href="/pages/admin-suggestions.html" class="hover:text-slate-900 hover:underline">Student suggestions</a>' : ""}
      </nav>
    </div>`;
  document.body.appendChild(footer);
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

// ---------------------------------------------------------------- stale copies in the browser cache

// Raise this together with the ?v= number on the pages' <script> / <link> tags and the
// version in /js/version.json whenever files in /js, /css or the pages change.
const CEMF_ASSET_VERSION = "22";

// Every page of the site, plus the shared files under the URLs older pages used.
const CEMF_CACHED_URLS = [
  "/", "/index.html",
  ...["about", "admin", "admin-clubs", "admin-reports", "admin-resources", "admin-suggestions",
    "admin-users", "admin-volunteers",
    "announcements", "apply", "check-in", "club", "club-feedback", "event", "events",
    "feedback", "kiosk", "login", "manage-club", "manage-events", "messages", "my-tickets",
    "notifications", "profile", "register", "resources", "suggestions", "verify"].map((name) => `/pages/${name}.html`),
  "/js/api.js", "/js/auth.js", "/js/bookings.js", "/js/certificates.js", "/js/config.js", "/js/theme.js",
  "/css/theme.css",
];

// A browser may keep showing pages it saved from a server that sent no caching headers
// (such as `python -m http.server`) without asking the server again, so after an update
// an old page could still draw the old top bar with old scripts. Once per asset version,
// download every page and shared file again ("reload" replaces the saved copy), so the
// next page opened is the current one, whatever server is used.
function refreshStaleCopies() {
  let done;
  try {
    done = localStorage.getItem("cemf.assetVersion") === CEMF_ASSET_VERSION;
  } catch {
    return;  // storage unavailable: nothing to remember the version in
  }
  if (done || !("fetch" in window)) return;
  Promise.all(CEMF_CACHED_URLS.map((url) => fetch(url, { cache: "reload", credentials: "same-origin" })
    .then((r) => r.ok || r.status === 404)
    .catch(() => false)))
    .then((results) => {
      if (results.every(Boolean)) {
        try { localStorage.setItem("cemf.assetVersion", CEMF_ASSET_VERSION); } catch { /* ignore */ }
      }
    });
}

// A tab left open across an update keeps running the old page and scripts. When the page
// loads or the tab is shown again, ask the server for the current version (never cached);
// if it is newer than this script, download fresh copies and reload once.
function reloadIfOutdated() {
  if (!("fetch" in window)) return;
  fetch(`/js/version.json?t=${Date.now()}`, { cache: "no-store", credentials: "same-origin" })
    .then((r) => (r.ok ? r.json() : null))
    .then((current) => {
      const version = current && String(current.version);
      if (!version || version === CEMF_ASSET_VERSION) return;
      try {
        if (sessionStorage.getItem("cemf.reloadedFor") === version) return;  // no loops
        sessionStorage.setItem("cemf.reloadedFor", version);
        localStorage.removeItem("cemf.assetVersion");
      } catch {
        return;
      }
      Promise.all(CEMF_CACHED_URLS.map((url) => fetch(url, { cache: "reload", credentials: "same-origin" })
        .catch(() => null)))
        .then(() => location.reload());
    })
    .catch(() => {});
}

window.addEventListener("load", () => {
  reloadIfOutdated();
  setTimeout(refreshStaleCopies, 500);
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") reloadIfOutdated();
});

document.addEventListener("DOMContentLoaded", () => {
  installAccessibilityHelpers();
  installBidiSupport();
  renderHeader();
  renderSectionTabs();
  renderFooter();
  if (cemfAuth.isLoggedIn()) {
    cemfAuth.refreshProfile().then(() => {
      renderHeader();
      renderSectionTabs();
    }).catch(() => {});
    cemfNotifications.start();
  }
});
