// Venue & equipment bookings: shared by the event page, Manage events and the
// Venues & equipment page.
//
// NOTE: keep this file pure ASCII (use \uXXXX escapes): the simple Python dev server
// serves .js without a charset, so other characters can show up garbled.
//
// A booking holds a resource for a time slot: setup before the event, the event
// itself and clean-up after it. Other events can use the same room or equipment as
// soon as the slot ends. Requests wait for an administrator's approval (an admin's
// own requests are approved at once).

window.cemfBookings = (() => {
  const DASH = "\u2013";
  const DOT = "\u00b7";
  const DEFAULT_BUFFER_MIN = 30;
  const MAX_BUFFER_MIN = 360;

  const STATUS = {
    pending: ["Pending approval", "bg-amber-50 text-amber-800 ring-amber-200"],
    confirmed: ["Approved", "bg-green-50 text-green-800 ring-green-200"],
    rejected: ["Rejected", "bg-red-50 text-red-800 ring-red-200"],
    cancelled: ["Cancelled", "bg-slate-100 text-slate-600 ring-slate-200"],
  };
  const TYPES = { room: "Room", hall: "Hall", lab: "Lab", other: "Space", equipment: "Equipment" };

  function statusBadge(status) {
    const [label, style] = STATUS[status] ?? [status, STATUS.cancelled[1]];
    return `<span class="inline-flex whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${style}">${escapeHtml(label)}</span>`;
  }

  const typeLabel = (t) => TYPES[t] ?? t;
  const minutes = (a, b) => Math.round((new Date(b) - new Date(a)) / 60000);

  function duration(min) {
    if (min < 60) return `${min} min`;
    const h = Math.floor(min / 60);
    const m = min % 60;
    return m ? `${h} h ${m} min` : `${h} h`;
  }

  // "Sun 6 Dec 2026, 17:30 - 21:30" plus the setup / clean-up around the event.
  function slotText(b, eventStart, eventEnd) {
    let text = formatRange(b.start_time, b.end_time);
    if (eventStart && eventEnd) {
      const setup = minutes(b.start_time, eventStart);
      const cleanup = minutes(eventEnd, b.end_time);
      const parts = [];
      if (setup > 0) parts.push(`setup ${duration(setup)}`);
      if (cleanup > 0) parts.push(`clean-up ${duration(cleanup)}`);
      if (parts.length) text += ` (${parts.join(", ")})`;
    }
    return text;
  }

  // One booking as a list item. `event` (or b.event_*) adds the setup / clean-up times.
  function bookingItem(b, { event = null, canCancel = false, showEvent = false } = {}) {
    const evStart = event?.start_time ?? b.event_start_time;
    const evEnd = event?.end_time ?? b.event_end_time;
    const qty = b.quantity > 1 ? ` <span class="text-sm font-normal text-slate-600">\u00d7 ${b.quantity}</span>` : "";
    const action = canCancel && (b.status === "pending" || b.status === "confirmed")
      ? `<button type="button" data-cancel-booking="${b.id}" data-event="${b.event_id}" data-name="${escapeHtml(b.resource_name)}"
           class="shrink-0 rounded-lg px-3 py-1.5 text-sm text-red-700 hover:bg-red-50">${b.status === "pending" ? "Withdraw" : "Release"}</button>`
      : "";
    return `
      <li class="flex flex-wrap items-start justify-between gap-2 py-3">
        <div class="min-w-0 flex-1">
          <p class="flex flex-wrap items-center gap-2 font-medium">
            <span>${escapeHtml(b.resource_name)}${qty}</span>
            ${b.resource_type ? `<span class="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-normal text-slate-600">${escapeHtml(typeLabel(b.resource_type))}</span>` : ""}
            ${statusBadge(b.status)}
          </p>
          ${showEvent && b.event_title ? `<p class="text-sm"><a href="/pages/event.html?id=${b.event_id}" class="text-brand-700 hover:underline">${escapeHtml(b.event_title)}</a></p>` : ""}
          <p class="text-xs text-slate-500">${escapeHtml(slotText(b, evStart, evEnd))}${b.resource_location ? ` ${DOT} ${escapeHtml(b.resource_location)}` : ""}</p>
          ${b.decision_note ? `<p class="mt-1 rounded-lg bg-slate-50 px-2 py-1 text-xs text-slate-700"><span class="font-medium">Administrator:</span> ${escapeHtml(b.decision_note)}</p>` : ""}
          ${b.notes ? `<p class="mt-1 text-xs text-slate-500">Your note: ${escapeHtml(b.notes)}</p>` : ""}
        </div>
        ${action}
      </li>`;
  }

  // Withdraw a pending request or release an approved booking (button from bookingItem).
  async function cancelFromButton(btn) {
    const verb = btn.textContent.trim() === "Withdraw" ? "Withdraw the request for" : "Release";
    if (!confirm(`${verb} ${btn.dataset.name}?`)) return false;
    await api.post("event", `/events/${btn.dataset.event}/bookings/${btn.dataset.cancelBooking}/cancel`);
    return true;
  }

  let resourcesPromise = null;
  function loadResources({ refresh = false } = {}) {
    if (refresh || !resourcesPromise) {
      resourcesPromise = api.get("resource", "/resources?limit=100").then((p) => p.items).catch((err) => {
        resourcesPromise = null;
        throw err;
      });
    }
    return resourcesPromise;
  }

  // The default slot around an event: 30 minutes each side, but setup can't start in
  // the past.
  function defaultBuffers(event) {
    const untilStart = Math.floor((new Date(event.start_time) - Date.now()) / 60000) - 1;
    return { setup: Math.max(0, Math.min(DEFAULT_BUFFER_MIN, untilStart)), cleanup: DEFAULT_BUFFER_MIN };
  }

  function slotFor(event, setupMin, cleanupMin) {
    return {
      start: new Date(new Date(event.start_time).getTime() - setupMin * 60000).toISOString(),
      end: new Date(new Date(event.end_time).getTime() + cleanupMin * 60000).toISOString(),
    };
  }

  const timeOnly = (iso) => new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

  // ------------------------------------------------------------ request form
  //
  // mountRequestForm(root, {
  //   event,            // a fixed event, or null to choose one from `events`
  //   events,           // () => list of the club's events that can still take bookings
  //   onDone,           // async () => {} after a successful request
  //   onEventChange,    // (event) => {} when another event is chosen
  //   alertEl,          // element for success / error messages
  //   kinds,            // what can be requested: ["venue", "equipment"] (default) or one
  //                     // of them, e.g. ["equipment"] once the event has its venue
  // })
  function mountRequestForm(root, {
    event = null, events = () => [], onDone = async () => {}, onEventChange = () => {}, alertEl,
    kinds = ["venue", "equipment"],
  }) {
    const uid = `bk${Math.random().toString(36).slice(2, 8)}`;
    const admin = cemfAuth.isAdmin();
    root.innerHTML = `
      <form class="space-y-4" novalidate>
        ${event ? "" : `
          <div>
            <label for="${uid}-event" class="block text-sm font-medium">Event</label>
            <select id="${uid}-event" class="mt-1 block w-full rounded-lg border border-slate-300 bg-surface px-3 py-2"></select>
          </div>`}
        <fieldset data-kind-picker>
          <legend class="text-sm font-medium">What do you need?</legend>
          <div class="mt-1 inline-flex rounded-lg border border-slate-300 bg-surface p-0.5 text-sm" role="group">
            <button type="button" data-kind="venue" aria-pressed="true" class="rounded-md px-3 py-1 font-medium aria-pressed:bg-brand-600 aria-pressed:text-on-brand">Venue</button>
            <button type="button" data-kind="equipment" aria-pressed="false" class="rounded-md px-3 py-1 font-medium aria-pressed:bg-brand-600 aria-pressed:text-on-brand">Equipment</button>
          </div>
        </fieldset>
        <div class="grid gap-3 sm:grid-cols-[1fr_7rem]">
          <div>
            <label for="${uid}-resource" class="block text-sm font-medium" data-resource-label>Venue</label>
            <select id="${uid}-resource" class="mt-1 block w-full rounded-lg border border-slate-300 bg-surface px-3 py-2"></select>
          </div>
          <div data-qty-box hidden>
            <label for="${uid}-qty" class="block text-sm font-medium">Quantity</label>
            <input id="${uid}-qty" type="number" min="1" value="1" class="mt-1 block w-full rounded-lg border border-slate-300 bg-surface px-3 py-2" />
          </div>
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label for="${uid}-setup" class="block text-sm font-medium">Setup before (min)</label>
            <input id="${uid}-setup" type="number" min="0" max="${MAX_BUFFER_MIN}" step="5" value="${DEFAULT_BUFFER_MIN}" class="mt-1 block w-full rounded-lg border border-slate-300 bg-surface px-3 py-2" />
          </div>
          <div>
            <label for="${uid}-cleanup" class="block text-sm font-medium">Clean-up after (min)</label>
            <input id="${uid}-cleanup" type="number" min="0" max="${MAX_BUFFER_MIN}" step="5" value="${DEFAULT_BUFFER_MIN}" class="mt-1 block w-full rounded-lg border border-slate-300 bg-surface px-3 py-2" />
          </div>
        </div>
        <p class="text-xs text-slate-500">Includes setup and clean-up time (30 min each by default).</p>
        <p data-slot class="text-sm text-slate-700"></p>
        <div data-availability aria-live="polite" class="text-sm"></div>
        <div>
          <label for="${uid}-notes" class="block text-sm font-medium">Notes for the administrator <span class="font-normal text-slate-500">(optional)</span></label>
          <input id="${uid}-notes" maxlength="500" placeholder="e.g. we need the stage and two tables" class="mt-1 block w-full rounded-lg border border-slate-300 bg-surface px-3 py-2" />
        </div>
        <button data-submit class="w-full rounded-lg bg-brand-600 px-4 py-2.5 font-medium text-on-brand hover:bg-brand-700 disabled:opacity-50" disabled>${admin ? "Book (approved at once)" : "Send booking request"}</button>
        <p class="text-xs text-slate-500">${admin ? "As an administrator, your bookings are approved straight away." : "An administrator reviews each request; you'll get a notification when it's approved or rejected."}</p>
      </form>`;

    const form = root.querySelector("form");
    const $ = (id) => root.querySelector(`#${uid}-${id}`);
    const availEl = root.querySelector("[data-availability]");
    const slotEl = root.querySelector("[data-slot]");
    const submit = root.querySelector("[data-submit]");
    let kind = kinds[0];
    let resources = [];
    let checkTimer = null;
    let lastCheck = 0;

    const currentEvent = () => event ?? events().find((e) => String(e.id) === $("event")?.value) ?? null;
    const currentResource = () => resources.find((r) => String(r.id) === $("resource").value) ?? null;

    function fillEvents() {
      if (event) return;
      const list = events();
      $("event").innerHTML = list.length
        ? list.map((e) => `<option value="${e.id}">${escapeHtml(e.title)} ${DOT} ${escapeHtml(formatDateTime(e.start_time))}${e.status === "draft" ? " (draft)" : ""}</option>`).join("")
        : `<option value="">No upcoming events: create one in Manage events first</option>`;
    }

    function fillResources() {
      const list = resources.filter((r) => (kind === "venue" ? r.is_venue : !r.is_venue));
      root.querySelector("[data-resource-label]").textContent = kind === "venue" ? "Venue" : "Equipment";
      root.querySelector("[data-qty-box]").hidden = kind === "venue";
      $("resource").innerHTML = list.length
        ? `<option value="">Choose ${kind === "venue" ? "a venue" : "equipment"}\u2026</option>` + list.map((r) => {
            const detail = r.is_venue
              ? [typeLabel(r.resource_type), r.capacity ? `${r.capacity} seats` : "", r.location].filter(Boolean).join(` ${DOT} `)
              : `${r.quantity} in stock`;
            return `<option value="${r.id}">${escapeHtml(r.name)} (${escapeHtml(detail)})</option>`;
          }).join("")
        : `<option value="">No ${kind === "venue" ? "venues" : "equipment"} in the inventory yet</option>`;
    }

    function setBuffersFromEvent() {
      const ev = currentEvent();
      if (!ev) return;
      const { setup, cleanup } = defaultBuffers(ev);
      $("setup").value = setup;
      $("cleanup").value = cleanup;
    }

    function buffers() {
      const clamp = (v) => Math.max(0, Math.min(MAX_BUFFER_MIN, Math.round(Number(v) || 0)));
      return { setup: clamp($("setup").value), cleanup: clamp($("cleanup").value) };
    }

    function renderSlot() {
      const ev = currentEvent();
      if (!ev) {
        slotEl.textContent = "";
        return null;
      }
      const { setup, cleanup } = buffers();
      const slot = slotFor(ev, setup, cleanup);
      slotEl.innerHTML = `Booked slot: <span class="font-medium">${escapeHtml(formatRange(slot.start, slot.end))}</span>
        <span class="block text-xs text-slate-500">Event ${escapeHtml(timeOnly(ev.start_time))}${DASH}${escapeHtml(timeOnly(ev.end_time))}, setup from ${escapeHtml(timeOnly(slot.start))}, clean-up until ${escapeHtml(timeOnly(slot.end))}</span>`;
      return slot;
    }

    function message(kindClass, html) {
      const styles = {
        ok: "border-green-200 bg-green-50 text-green-800",
        bad: "border-red-200 bg-red-50 text-red-800",
        info: "border-slate-200 bg-slate-50 text-slate-700",
      };
      return `<p class="rounded-lg border px-3 py-2 ${styles[kindClass]}">${html}</p>`;
    }

    async function checkAvailability() {
      const ev = currentEvent();
      const r = currentResource();
      const slot = renderSlot();
      submit.disabled = true;
      if (!ev || !r || !slot) {
        availEl.innerHTML = "";
        return;
      }
      if (new Date(slot.start) <= new Date()) {
        availEl.innerHTML = message("bad", "Setup would start in the past. Reduce the setup time.");
        return;
      }
      const qty = r.is_venue ? 1 : Math.max(1, Math.round(Number($("qty").value) || 1));
      if (!r.is_venue && qty > r.quantity) {
        availEl.innerHTML = message("bad", `Only ${r.quantity} ${escapeHtml(r.name)} exist in the inventory.`);
        return;
      }
      const stamp = ++lastCheck;
      availEl.innerHTML = message("info", "Checking availability\u2026");
      try {
        const params = new URLSearchParams({ start_time: slot.start, end_time: slot.end, quantity: qty });
        const a = await api.get("resource", `/resources/${r.id}/availability?${params}`);
        if (stamp !== lastCheck) return;
        const lines = [];
        if (!a.is_available) {
          if (r.is_venue) {
            const taken = a.busy.map((s) => `${timeOnly(s.start_time)}${DASH}${timeOnly(s.end_time)}`).join(", ");
            lines.push(message("bad", `<span class="font-medium">Not available.</span> ${escapeHtml(r.name)} is already booked ${escapeHtml(taken)} during this slot. Try another venue or time.`));
          } else {
            lines.push(message("bad", `<span class="font-medium">Not enough in stock.</span> Only ${a.available_quantity} of ${a.total_quantity} are free for this whole slot (${qty} requested).`));
          }
        } else {
          lines.push(message("ok", r.is_venue
            ? `<span class="font-medium">Free</span> for this whole slot.`
            : `<span class="font-medium">${a.available_quantity} of ${a.total_quantity} free</span> for this whole slot.`));
          if (r.is_venue && r.capacity && ev.capacity && r.capacity < ev.capacity) {
            lines.push(message("info", `${escapeHtml(r.name)} seats ${r.capacity}, but the event allows ${ev.capacity} registrations.`));
          }
        }
        if (a.pending.length) {
          lines.push(message("info", `${a.pending.length} other request${a.pending.length === 1 ? " is" : "s are"} waiting for approval at this time; the administrator decides which one gets it.`));
        }
        availEl.innerHTML = lines.join("");
        submit.disabled = !a.is_available;
      } catch (err) {
        if (stamp === lastCheck) availEl.innerHTML = message("bad", escapeHtml(err.message));
      }
    }

    function scheduleCheck() {
      clearTimeout(checkTimer);
      checkTimer = setTimeout(checkAvailability, 250);
    }

    root.querySelectorAll("[data-kind]").forEach((b) => b.addEventListener("click", () => {
      kind = b.dataset.kind;
      root.querySelectorAll("[data-kind]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      fillResources();
      scheduleCheck();
    }));
    $("event")?.addEventListener("change", () => {
      setBuffersFromEvent();
      scheduleCheck();
      if (currentEvent()) onEventChange(currentEvent());
    });
    for (const id of ["resource", "qty", "setup", "cleanup"]) {
      $(id).addEventListener("input", scheduleCheck);
      $(id).addEventListener("change", scheduleCheck);
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const ev = currentEvent();
      const r = currentResource();
      if (!ev || !r) return;
      const { setup, cleanup } = buffers();
      const slot = slotFor(ev, setup, cleanup);
      submit.disabled = true;
      try {
        const b = await api.post("event", `/events/${ev.id}/bookings`, {
          resource_id: r.id,
          quantity: r.is_venue ? 1 : Math.max(1, Math.round(Number($("qty").value) || 1)),
          start_time: slot.start,
          end_time: slot.end,
          notes: $("notes").value.trim() || null,
        });
        $("notes").value = "";
        $("resource").value = "";
        availEl.innerHTML = "";
        if (alertEl) {
          showAlert(alertEl, b.status === "confirmed"
            ? `${r.name} is booked for ${ev.title}.`
            : `Request sent: ${r.name} for ${ev.title}. You'll be notified when an administrator approves or rejects it.`, "success");
        }
        await onDone(b);
      } catch (err) {
        const details = (err.errors ?? []).map((x) => x.message).join(" ");
        availEl.innerHTML = message("bad", escapeHtml(details ? `${err.message}: ${details}` : err.message));
      } finally {
        submit.disabled = false;
        scheduleCheck();
      }
    });

    // Show only the allowed kinds: the Venue / Equipment switch is hidden for just one.
    function applyKinds() {
      if (!kinds.includes(kind)) kind = kinds[0];
      root.querySelector("[data-kind-picker]").hidden = kinds.length < 2;
      root.querySelectorAll("[data-kind]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.kind === kind)));
    }
    applyKinds();

    const api_ = {
      setKinds(list) {
        const before = kind;
        kinds = list.length ? list : ["venue", "equipment"];
        applyKinds();
        if (kind !== before) {
          fillResources();
          scheduleCheck();
        }
      },
      async refresh({ reloadResources = false } = {}) {
        try {
          resources = (await loadResources({ refresh: reloadResources })).filter((r) => r.is_active);
        } catch (err) {
          availEl.innerHTML = message("bad", escapeHtml(err.message));
        }
        const keepEvent = $("event")?.value;
        fillEvents();
        if (keepEvent && $("event") && [...$("event").options].some((o) => o.value === keepEvent)) $("event").value = keepEvent;
        const keepResource = $("resource").value;
        fillResources();
        if (keepResource) $("resource").value = keepResource;
        setBuffersFromEvent();
        scheduleCheck();
      },
      setEvent(ev) {
        event = ev;
        setBuffersFromEvent();
        scheduleCheck();
      },
      selectEvent(id) {
        if ($("event")) {
          $("event").value = String(id);
          setBuffersFromEvent();
          scheduleCheck();
          if (currentEvent()) onEventChange(currentEvent());
        }
      },
      currentEvent,
      selectResource(r) {
        kind = r.is_venue ? "venue" : "equipment";
        if (!kinds.includes(kind)) return;
        root.querySelectorAll("[data-kind]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.kind === kind)));
        fillResources();
        $("resource").value = String(r.id);
        scheduleCheck();
        $("resource").focus();
      },
    };
    api_.ready = api_.refresh();  // resolves once the event and resource lists are filled
    return api_;
  }

  return {
    STATUS, DEFAULT_BUFFER_MIN, statusBadge, typeLabel, bookingItem, cancelFromButton, slotText,
    loadResources, mountRequestForm, defaultBuffers, slotFor, timeOnly,
  };
})();
