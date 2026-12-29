"use strict";
const $ = (id) => document.getElementById(id);
const money = (cents) => (cents / 100).toLocaleString("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
let reportVersion = 0, auditVersion = 0;
const cell = (tag, content, className = "") => { const node = document.createElement(tag); node.textContent = content; node.className = className; return node; };
function query() { const q = new URLSearchParams(); for (const key of ["month", "provider", "status"]) if ($(key).value) q.set(key, $(key).value); return q.toString(); }
async function request(url, options) { const response = await fetch(url, options); const data = await response.json(); if (!response.ok) throw new Error(data.error || "The request could not be completed."); return data; }
function options(id, records, value, label, empty) {
  const select = $(id), selected = select.value;
  select.replaceChildren(new Option(empty, ""), ...records.map(r => new Option(r[label], r[value])));
  if ([...select.options].some(o => o.value === selected)) select.value = selected;
}
function emptyRow(body, columns, message) { const tr = document.createElement("tr"), td = cell("td", message, "empty"); td.colSpan = columns; tr.append(td); body.append(tr); }
function render(data) {
  const s = data.summary;
  $("claims").textContent = s.claims.toLocaleString(); $("amount").textContent = money(s.amount_cents); $("approved").textContent = money(s.approved_cents); $("pending").textContent = s.pending; $("rejected").textContent = `${s.rejected} rejected claim${s.rejected === 1 ? "" : "s"} in view`;
  options("month", data.options.months, "month", "month", "All months"); options("provider", data.options.providers, "id", "name", "All providers");
  $("monthly").replaceChildren();
  const maximum = Math.max(1, ...data.monthly.map(r => r.amount_cents));
  for (const r of data.monthly) { const bar = cell("div", "", "bar"), fill = cell("div", "", "fill"); fill.style.height = `${Math.max(8, r.amount_cents / maximum * 115)}px`; bar.append(cell("strong", money(r.amount_cents)), fill, cell("span", r.month)); $("monthly").append(bar); }
  if (!data.monthly.length) $("monthly").append(cell("p", "No claims match these filters. Import a file or reset the filters.", "empty"));
  $("providers").replaceChildren();
  for (const r of data.providers) { const item = cell("div", "", "provider-item"), description = cell("div", ""); description.append(cell("strong", r.provider), cell("small", `${r.claims} claims`)); item.append(cell("span", r.provider.split(" ").slice(0, 2).map(w => w[0]).join(""), "provider-badge"), description, cell("b", money(r.amount_cents))); $("providers").append(item); }
  if (!data.providers.length) $("providers").append(cell("p", "No providers in this view.", "empty"));
  $("categories").replaceChildren();
  for (const r of data.categories) { const tr = document.createElement("tr"); for (const v of [r.category, r.claims, money(r.amount_cents)]) tr.append(cell("td", v)); $("categories").append(tr); }
  if (!data.categories.length) emptyRow($("categories"), 3, "No service categories in this view.");
  $("batches").replaceChildren();
  for (const b of data.batches) { const tr = document.createElement("tr"), name = cell("td", ""), action = cell("td", ""), button = cell("button", "View rows", "audit-button"); name.append(cell("span", b.name, "batch-name"), cell("span", b.created_at, "time")); button.type = "button"; button.setAttribute("aria-label", `View rows for batch ${b.id}`); button.addEventListener("click", () => audit(b.id)); action.append(button); tr.append(name, ...[b.row_count, b.loaded, b.duplicates, b.rejected].map(v => cell("td", v)), action); $("batches").append(tr); }
  if (!data.batches.length) emptyRow($("batches"), 6, "No imports yet. Download the sample and import it above.");
  $("quality").textContent = `${data.quality.staged} staged rows · ${data.quality.duplicates} skipped duplicates · ${data.quality.rejected} rejected rows. All batches; independent of report filters. Showing the latest 20 batches.`;
}
async function load() {
  const version = ++reportVersion;
  $("report-status").textContent = "Loading reports…"; $("report-status").classList.remove("error"); $("metrics").classList.add("is-stale"); $("retry").hidden = true;
  $("export").href = `/api/export?${query()}`;
  try { const data = await request(`/api/report?${query()}`); if (version !== reportVersion) return; render(data); $("metrics").classList.remove("is-stale"); $("report-status").textContent = "Report is up to date. Amounts include the selected claim statuses."; }
  catch (error) { if (version !== reportVersion) return; $("report-status").textContent = `Report could not be refreshed: ${error.message} Previous figures may be out of date.`; $("report-status").classList.add("error"); $("retry").hidden = false; }
}
async function audit(id) {
  const version = ++auditVersion; $("audit").hidden = false; $("audit-title").textContent = `Batch ${id} / row audit`; $("audit-status").textContent = "Loading row outcomes…"; $("audit-rows").replaceChildren();
  try { const data = await request(`/api/batches/${id}`); if (version !== auditVersion) return; for (const r of data.rows) { const tr = document.createElement("tr"), result = cell("td", ""); result.append(cell("span", r.outcome, `pill ${r.outcome}`)); tr.append(cell("td", r.row_number), result, cell("td", r.reason)); $("audit-rows").append(tr); } $("audit-status").textContent = `${data.rows.length} source rows checked. CSV row numbers include the header.`; }
  catch (error) { if (version === auditVersion) $("audit-status").textContent = error.message; }
}
$("close-audit").addEventListener("click", () => { auditVersion++; $("audit").hidden = true; });
$("filters").addEventListener("change", load); $("filters").addEventListener("reset", () => { setTimeout(load, 0); }); $("retry").addEventListener("click", load);
$("upload").addEventListener("submit", async (event) => {
  event.preventDefault(); const file = $("file").files[0]; if (!file) return;
  $("upload-status").classList.remove("error");
  if (file.size > 256000) { $("upload-status").textContent = "Choose a CSV smaller than 256 KB."; $("upload-status").classList.add("error"); return; }
  $("import-button").disabled = true; $("upload-status").textContent = "Validating and loading…";
  try { const csv = await file.text(); const result = await request("/api/import", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({csv, name: file.name})}); $("upload-status").textContent = `Batch ${result.id}: ${result.loaded} loaded, ${result.duplicates} duplicates skipped, ${result.rejected} rejected. Review row details below.`; $("file").value = ""; await load(); }
  catch (error) { $("upload-status").textContent = `Import failed: ${error.message}`; $("upload-status").classList.add("error"); }
  finally { $("import-button").disabled = false; }
});
load();
