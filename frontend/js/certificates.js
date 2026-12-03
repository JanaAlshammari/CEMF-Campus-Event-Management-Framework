// Certificate cards (Arabic, right-to-left) with download, print and verification links.
// Used on the student's profile. Kept pure ASCII (Arabic is written as \uXXXX escapes).
const cemfCertificates = (() => {
  // "10 \u062f\u064a\u0633\u0645\u0628\u0631 2026" (Gregorian calendar, Western digits).
  function arabicDate(iso) {
    return new Date(iso).toLocaleDateString("ar-u-ca-gregory-nu-latn", { day: "numeric", month: "long", year: "numeric" });
  }

  function hours(h) {
    return Number(h).toLocaleString("en", { maximumFractionDigits: 1 });
  }

  const STATUS = {
    issued: "",
    pending: '<span class="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">\u0642\u064a\u062f \u0627\u0644\u0625\u0635\u062f\u0627\u0631</span>',
    failed: '<span class="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">\u064a\u064f\u0639\u0627\u062f \u0625\u0635\u062f\u0627\u0631\u0647\u0627 \u0639\u0646\u062f \u0627\u0644\u062a\u062d\u0645\u064a\u0644</span>',
  };

  function actions(c) {
    const verify = `/pages/verify.html?code=${encodeURIComponent(c.certificate_uid)}`;
    return `
      <div class="mt-4 flex flex-wrap items-center gap-2">
        <button type="button" data-cert-download="${escapeHtml(c.download_url.replace(/^\/api\/v1/, ""))}" data-cert-uid="${escapeHtml(c.certificate_uid)}"
          class="rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-on-brand hover:bg-brand-700">\u062a\u062d\u0645\u064a\u0644 PDF</button>
        <button type="button" data-cert-print="${escapeHtml(c.download_url.replace(/^\/api\/v1/, ""))}"
          class="rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium hover:bg-slate-100">\u0637\u0628\u0627\u0639\u0629</button>
        <a href="${verify}" target="_blank" rel="noopener" class="text-sm font-medium text-brand-700 hover:underline">\u0631\u0627\u0628\u0637 \u0627\u0644\u062a\u062d\u0642\u0642</a>
      </div>
      <p class="mt-2 text-xs text-slate-500">\u0631\u0642\u0645 \u0627\u0644\u0634\u0647\u0627\u062f\u0629: <span dir="ltr" class="font-mono">${escapeHtml(c.certificate_uid)}</span></p>`;
  }

  function college(c) {
    const name = c.college_name_ar || c.college_name;
    return name ? `<p class="text-sm text-slate-600">${escapeHtml(name)}</p>` : "";
  }

  // End-of-term volunteering certificate.
  function termCard(c) {
    const clubs = c.clubs.map((k) => k.name).join("\u060c ");
    return `
      <li class="flex flex-col rounded-2xl border border-emerald-200 bg-surface p-5 shadow-sm">
        <div class="flex items-start justify-between gap-3">
          <div class="min-w-0">
            <p class="text-xs font-semibold text-emerald-700">\u0634\u0647\u0627\u062f\u0629 \u0627\u0644\u0639\u0645\u0644 \u0627\u0644\u062a\u0637\u0648\u0639\u064a \u0644\u0646\u0647\u0627\u064a\u0629 \u0627\u0644\u0641\u0635\u0644</p>
            <h4 class="mt-1 font-semibold" dir="auto">${escapeHtml(ltrYears(c.term_label))}</h4>
            ${college(c)}
          </div>
          ${STATUS[c.status] ?? ""}
        </div>
        <p class="mt-3 flex items-baseline gap-2"><span class="text-3xl font-semibold tabular-nums text-emerald-700 dark:text-emerald-400">${hours(c.volunteer_hours)}</span>
          <span class="text-sm text-slate-600">\u0633\u0627\u0639\u0629 \u062a\u0637\u0648\u0639\u064a\u0629</span></p>
        <p class="mt-1 text-sm text-slate-600">${escapeHtml(clubs)}</p>
        ${actions(c)}
      </li>`;
  }

  // Attendance certificate.
  function attendanceCard(c) {
    return `
      <li class="flex flex-col rounded-2xl border border-slate-200 bg-surface p-5 shadow-sm">
        <div class="flex items-start justify-between gap-3">
          <div class="min-w-0">
            <p class="text-xs font-semibold text-brand-700">\u0634\u0647\u0627\u062f\u0629 \u062d\u0636\u0648\u0631</p>
            <h4 class="mt-1 font-semibold" dir="auto">${escapeHtml(c.event_title)}</h4>
            <p class="text-sm text-slate-600"><span dir="auto">${escapeHtml(c.club_name)}</span> \u00b7 ${arabicDate(c.event_start)}</p>
            ${college(c)}
          </div>
          ${STATUS[c.status] ?? ""}
        </div>
        ${actions(c)}
      </li>`;
  }

  // Print a PDF: load it into a hidden frame and open the print dialog (or a new tab).
  async function printPdf(path) {
    const url = URL.createObjectURL(await api.blob("attendance", path));
    const frame = document.createElement("iframe");
    frame.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
    frame.src = url;
    frame.onload = () => {
      try {
        frame.contentWindow.focus();
        frame.contentWindow.print();
      } catch {
        window.open(url, "_blank", "noopener");
      }
      setTimeout(() => { frame.remove(); URL.revokeObjectURL(url); }, 60000);
    };
    document.body.appendChild(frame);
  }

  // Download / print buttons inside `root`.
  function wire(root, alertEl) {
    root.addEventListener("click", async (e) => {
      const download = e.target.closest("[data-cert-download]");
      const print = e.target.closest("[data-cert-print]");
      try {
        if (download) await api.download("attendance", download.dataset.certDownload, `certificate-${download.dataset.certUid}.pdf`);
        if (print) await printPdf(print.dataset.certPrint);
      } catch (err) {
        showAlert(alertEl, err.message);
      }
    });
  }

  return { termCard, attendanceCard, wire, arabicDate };
})();

window.cemfCertificates = cemfCertificates;
