/* Agent Quota Monitor Frontend SPA (Zero-dependency Vanilla JS) */

const state = {
  providers: [],
  providerMap: {},
  dashboard: null,
  category: "all",
  providerFilter: "all",
  statusFilter: "all",
  search: "",
  viewMode: localStorage.getItem("aqm_view") || "grouped",
  privacyMode: localStorage.getItem("aqm_privacy") === "true",
  theme: localStorage.getItem("aqm_theme") || "dark",
  uiRefreshSec: 30,
  countdownSec: 30,
  selectedProviderId: "codex",
  drawerAccountId: null,
  discoveredCandidates: [],
};

const STATUS_LABELS = {
  healthy: "正常",
  warning: "接近上限",
  rate_limited: "已限流",
  exhausted: "余额耗尽",
  error: "异常",
  disabled: "已暂停",
  unknown: "待刷新",
};

// --- Utilities ---

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  return data;
}

function toast(message, type = "ok") {
  const wrap = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = `toast ${type === "err" ? "toast-err" : "toast-ok"}`;
  el.textContent = message;
  wrap.appendChild(el);
  setTimeout(() => el.remove(), 3600);
}

function formatMoney(amount, currency) {
  const num = Number(amount || 0);
  const sym = currency === "CNY" ? "¥" : currency === "USD" ? "$" : `${currency} `;
  return `${sym}${num.toFixed(2)}`;
}

function formatCountdown(isoStr) {
  if (!isoStr) return "--";
  const target = Date.parse(isoStr);
  if (Number.isNaN(target)) return isoStr;
  const diffSec = Math.floor((target - Date.now()) / 1000);
  if (diffSec <= 0) return "即将重置";
  const d = Math.floor(diffSec / 86400);
  const h = Math.floor((diffSec % 86400) / 3600);
  const m = Math.floor((diffSec % 3600) / 60);
  const s = diffSec % 60;
  if (d > 0) return `${d}天 ${h}小时后重置`;
  if (h > 0) return `${h}h ${m}m 后重置`;
  return `${m}m ${s}s 后重置`;
}

function formatRelativeTime(isoStr) {
  if (!isoStr) return "未刷新";
  const ts = Date.parse(isoStr);
  if (Number.isNaN(ts)) return isoStr;
  const diff = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diff < 60) return `${diff}秒前`;
  if (diff < 3600) return `${Math.floor(diff / 60)}分钟前`;
  return `${Math.floor(diff / 3600)}小时前`;
}

function progressClass(usedPct) {
  if (usedPct >= 90) return "fill-crit";
  if (usedPct >= 75) return "fill-warn";
  return "fill-ok";
}

function applyTheme(theme) {
  state.theme = theme;
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("aqm_theme", theme);
  document.getElementById("btnThemeToggle").textContent = theme === "dark" ? "☀ 浅色" : "🌙 深色";
}

function applyPrivacy(enabled) {
  state.privacyMode = enabled;
  document.body.classList.toggle("privacy-on", enabled);
  localStorage.setItem("aqm_privacy", String(enabled));
  const btn = document.getElementById("btnPrivacyToggle");
  btn.classList.toggle("active", enabled);
  btn.textContent = enabled ? "🙈 隐私开启" : "👁 隐私模式";
}

// --- Data Loading ---

async function loadProviders() {
  const data = await api("/api/providers");
  state.providers = data.providers || [];
  state.providerMap = Object.fromEntries(state.providers.map((p) => [p.id, p]));
  populateBatchProviderSelect();
}

async function loadDashboard(silent = false) {
  try {
    const data = await api("/api/dashboard");
    state.dashboard = data;
    state.uiRefreshSec = Number(data.settings?.auto_refresh_ui_sec || 30);
    state.countdownSec = state.uiRefreshSec;
    renderAll();
    if (state.drawerAccountId) {
      renderDrawerContent(state.drawerAccountId);
    }
  } catch (err) {
    if (!silent) toast(`加载失败: ${err.message}`, "err");
  }
}

// --- Rendering ---

function renderAll() {
  if (!state.dashboard) return;
  renderDemoBanner();
  renderKpis();
  renderProviderChips();
  renderAccounts();
}

function renderDemoBanner() {
  const hasDemo = Boolean(state.dashboard.has_demo);
  document.getElementById("demoBanner").classList.toggle("hidden", !hasDemo);
  document.getElementById("btnDemoToggle").textContent = hasDemo ? "重置演示" : "加载演示";
}

function renderKpis() {
  const kpis = state.dashboard.kpis || {};
  const sc = kpis.status_counts || {};
  document.getElementById("kpiTotalAccounts").textContent = sc.total ?? 0;
  const bad = (sc.rate_limited || 0) + (sc.exhausted || 0) + (sc.error || 0);
  document.getElementById("kpiHealthMeta").textContent =
    `正常 ${sc.healthy || 0} · 告警 ${sc.warning || 0} · 限流/异常 ${bad}`;

  const avgRem = kpis.avg_remaining_percent;
  document.getElementById("kpiAvgRemaining").textContent =
    avgRem !== null && avgRem !== undefined ? `${avgRem}%` : "--";
  document.getElementById("kpiNextReset").textContent = kpis.next_reset_at
    ? `最近重置: ${formatCountdown(kpis.next_reset_at)}`
    : "最近重置: --";

  const bals = kpis.balance_totals || {};
  const entries = Object.entries(bals);
  document.getElementById("kpiBalances").textContent = entries.length
    ? entries.map(([cur, val]) => formatMoney(val, cur)).join(" / ")
    : "--";

  document.getElementById("kpiPlatforms").textContent =
    `${kpis.active_providers_count || 0} / ${kpis.supported_providers_count || state.providers.length}`;
}

function renderProviderChips() {
  const groups = state.dashboard.groups || [];
  const wrap = document.getElementById("providerChips");
  const filteredGroups = groups.filter(
    (g) => state.category === "all" || g.category === state.category
  );

  if (!filteredGroups.length) {
    wrap.innerHTML = "";
    return;
  }

  const chips = [
    `<button class="chip ${state.providerFilter === "all" ? "active" : ""}" data-prov="all">全部 (${filteredGroups.reduce((s, g) => s + g.total, 0)})</button>`,
    ...filteredGroups.map(
      (g) => `
      <button class="chip ${state.providerFilter === g.provider ? "active" : ""}" data-prov="${escapeHtml(g.provider)}">
        <span class="chip-dot" style="background:${escapeHtml(g.color)}"></span>
        <span>${escapeHtml(g.short_name)} (${g.total})</span>
      </button>`
    ),
  ];
  wrap.innerHTML = chips.join("");
  wrap.querySelectorAll(".chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.providerFilter = btn.dataset.prov;
      renderProviderChips();
      renderAccounts();
    });
  });
}

function getFilteredAccounts() {
  const accounts = state.dashboard.accounts || [];
  const q = state.search.trim().toLowerCase();

  return accounts.filter((acc) => {
    const spec = state.providerMap[acc.provider] || {};
    if (state.category !== "all" && spec.category !== state.category) return false;
    if (state.providerFilter !== "all" && acc.provider !== state.providerFilter) return false;

    const st = acc.snapshot?.status || "unknown";
    if (state.statusFilter === "healthy" && st !== "healthy") return false;
    if (state.statusFilter === "warning" && st !== "warning") return false;
    if (
      state.statusFilter === "limited" &&
      !["rate_limited", "exhausted", "error"].includes(st)
    ) {
      return false;
    }

    if (q) {
      const hay = [
        acc.label,
        acc.provider,
        spec.name,
        spec.short_name,
        acc.group_tag,
        acc.notes,
        acc.snapshot?.account_identity,
        acc.snapshot?.plan,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function renderAccounts() {
  const allAccounts = state.dashboard.accounts || [];
  const emptyEl = document.getElementById("emptyState");
  const viewport = document.getElementById("accountsViewport");

  if (!allAccounts.length) {
    emptyEl.classList.remove("hidden");
    viewport.innerHTML = "";
    return;
  }
  emptyEl.classList.add("hidden");

  const filtered = getFilteredAccounts();
  if (!filtered.length) {
    viewport.innerHTML = `<div class="empty-state"><h2>没有符合筛选条件的账号</h2><p>试试清空搜索关键词或切换平台分类。</p></div>`;
    return;
  }

  const groupMetaMap = Object.fromEntries(
    (state.dashboard.groups || []).map((g) => [g.provider, g])
  );

  if (state.viewMode === "table") {
    viewport.innerHTML = renderTableView(filtered, groupMetaMap);
  } else if (state.viewMode === "grid") {
    viewport.innerHTML = `<div class="cards-grid">${filtered
      .map((acc) => renderAccountCard(acc, groupMetaMap[acc.provider]))
      .join("")}</div>`;
  } else {
    // Grouped by provider
    const byProv = new Map();
    for (const acc of filtered) {
      if (!byProv.has(acc.provider)) byProv.set(acc.provider, []);
      byProv.get(acc.provider).push(acc);
    }
    const html = [];
    for (const [provId, items] of byProv.entries()) {
      const spec = state.providerMap[provId] || {};
      const gMeta = groupMetaMap[provId] || {};
      const recHtml =
        items.length > 1 && gMeta.recommended_label
          ? `<div class="recommend-pill">★ 推荐优先使用: <strong>${escapeHtml(gMeta.recommended_label)}</strong></div>`
          : "";
      html.push(`
        <section class="provider-group">
          <div class="group-header">
            <div class="group-title-wrap">
              <span class="group-accent" style="background:${escapeHtml(spec.color || "#3b82f6")}"></span>
              <span class="group-title">${escapeHtml(spec.name || provId)}</span>
              <span class="group-count">${items.length} 个账号</span>
            </div>
            ${recHtml}
          </div>
          <div class="cards-grid">
            ${items.map((acc) => renderAccountCard(acc, gMeta)).join("")}
          </div>
        </section>
      `);
    }
    viewport.innerHTML = html.join("");
  }

  bindCardEvents();
}

function renderAccountCard(acc, groupMeta) {
  const spec = state.providerMap[acc.provider] || {};
  const snap = acc.snapshot || {};
  const st = snap.status || "unknown";
  const isRec = groupMeta && groupMeta.total > 1 && groupMeta.recommended_account_id === acc.id;

  const windows = snap.windows || [];
  const balances = snap.balances || [];

  const windowsHtml = windows.length
    ? `<div class="windows-list">
        ${windows
          .slice(0, 4)
          .map((w) => {
            const rem =
              w.remaining_percent !== undefined && w.remaining_percent !== null
                ? Number(w.remaining_percent)
                : Math.max(0, 100 - Number(w.used_percent || 0));
            return `
              <div class="window-row">
                <div class="window-header">
                  <span class="window-name">${escapeHtml(w.label)}</span>
                  <span class="window-nums">已用 ${Number(w.used_percent).toFixed(1)}% · 剩 ${rem.toFixed(1)}%</span>
                </div>
                <div class="progress-track">
                  <div class="progress-fill ${progressClass(w.used_percent)}" style="width:${Math.min(100, Math.max(0, w.used_percent))}%"></div>
                </div>
                ${
                  w.reset_at
                    ? `<div class="window-sub"><span>重置倒计时</span><span class="countdown-el" data-reset-at="${escapeHtml(w.reset_at)}">${escapeHtml(formatCountdown(w.reset_at))}</span></div>`
                    : ""
                }
              </div>
            `;
          })
          .join("")}
      </div>`
    : "";

  const balancesHtml = balances.length
    ? `<div class="balances-box">
        ${balances
          .map((b) => {
            const parts = [];
            if (b.topped_up_balance !== null && b.topped_up_balance !== undefined) {
              parts.push(`充值 ${formatMoney(b.topped_up_balance, b.currency)}`);
            }
            if (b.granted_balance !== null && b.granted_balance !== undefined) {
              parts.push(`赠金 ${formatMoney(b.granted_balance, b.currency)}`);
            }
            if (b.used_balance !== null && b.used_balance !== undefined && b.limit_balance) {
              parts.push(`已用 ${formatMoney(b.used_balance, b.currency)} / ${formatMoney(b.limit_balance, b.currency)}`);
            }
            return `
              <div class="balance-chip">
                <div class="balance-label">${escapeHtml(b.label || "可用余额")}</div>
                <div class="balance-amount sensitive">${escapeHtml(formatMoney(b.total_balance, b.currency))}</div>
                ${parts.length ? `<div class="balance-breakdown sensitive">${escapeHtml(parts.join(" · "))}</div>` : ""}
              </div>
            `;
          })
          .join("")}
      </div>`
    : "";

  const errHtml = snap.error_message
    ? `<div class="error-box">${escapeHtml(snap.error_message)}${snap.error_hint ? `<div style="margin-top:4px;opacity:0.9">💡 ${escapeHtml(snap.error_hint)}</div>` : ""}</div>`
    : "";

  return `
    <article class="account-card ${isRec ? "is-recommended" : ""}" style="--card-accent:${escapeHtml(spec.color || "#3b82f6")}" data-account-id="${escapeHtml(acc.id)}">
      <div class="card-top">
        <div class="card-title-area">
          <div class="card-provider-line">
            <span>${escapeHtml(spec.short_name || acc.provider)}</span>
            ${snap.plan ? `<span class="plan-tag">${escapeHtml(snap.plan)}</span>` : ""}
            ${acc.group_tag ? `<span class="plan-tag">${escapeHtml(acc.group_tag)}</span>` : ""}
            ${isRec ? `<span class="plan-tag" style="color:var(--emerald);border-color:rgba(16,185,129,0.4)">★ 推荐</span>` : ""}
          </div>
          <div class="card-label" title="${escapeHtml(acc.label)}">${escapeHtml(acc.label)}</div>
          ${snap.account_identity ? `<div class="card-identity sensitive">${escapeHtml(snap.account_identity)}</div>` : ""}
        </div>
        <span class="status-pill status-${escapeHtml(st)}">${escapeHtml(STATUS_LABELS[st] || st)}</span>
      </div>

      ${windowsHtml}
      ${balancesHtml}
      ${!windowsHtml && !balancesHtml && !errHtml ? `<div class="hint-text">暂无窗口或余额数据，点击右侧刷新试试。</div>` : ""}
      ${errHtml}

      <div class="card-footer">
        <span>更新于 ${escapeHtml(formatRelativeTime(snap.fetched_at))}${snap.latency_ms ? ` · ${snap.latency_ms}ms` : ""}</span>
        <div class="card-actions">
          <button class="btn btn-xs btn-ghost act-refresh" data-id="${escapeHtml(acc.id)}" title="立即刷新">↻</button>
          <button class="btn btn-xs btn-ghost act-detail" data-id="${escapeHtml(acc.id)}">详情</button>
          <button class="btn btn-xs btn-ghost act-edit" data-id="${escapeHtml(acc.id)}">编辑</button>
          <button class="btn btn-xs btn-danger-ghost act-delete" data-id="${escapeHtml(acc.id)}" title="删除">✕</button>
        </div>
      </div>
    </article>
  `;
}

function renderTableView(accounts, groupMetaMap) {
  const rows = accounts
    .map((acc) => {
      const spec = state.providerMap[acc.provider] || {};
      const snap = acc.snapshot || {};
      const st = snap.status || "unknown";
      const w0 = (snap.windows || [])[0];
      const b0 = (snap.balances || [])[0];
      const quotaCol = w0
        ? `${w0.label}: 已用 ${Number(w0.used_percent).toFixed(1)}%`
        : b0
        ? `<span class="sensitive">${formatMoney(b0.total_balance, b0.currency)}</span>`
        : "--";
      const resetCol = w0?.reset_at
        ? `<span class="countdown-el" data-reset-at="${escapeHtml(w0.reset_at)}">${escapeHtml(formatCountdown(w0.reset_at))}</span>`
        : "--";
      const isRec = groupMetaMap[acc.provider]?.recommended_account_id === acc.id;

      return `
        <tr>
          <td><strong>${escapeHtml(spec.short_name || acc.provider)}</strong></td>
          <td>${escapeHtml(acc.label)} ${isRec ? `<span class="plan-tag" style="color:var(--emerald)">★</span>` : ""}</td>
          <td><span class="plan-tag">${escapeHtml(snap.plan || "--")}</span></td>
          <td><span class="status-pill status-${escapeHtml(st)}">${escapeHtml(STATUS_LABELS[st] || st)}</span></td>
          <td>${quotaCol}</td>
          <td>${resetCol}</td>
          <td>${escapeHtml(formatRelativeTime(snap.fetched_at))}</td>
          <td>
            <button class="btn btn-xs btn-ghost act-refresh" data-id="${escapeHtml(acc.id)}">刷新</button>
            <button class="btn btn-xs btn-ghost act-detail" data-id="${escapeHtml(acc.id)}">详情</button>
            <button class="btn btn-xs btn-ghost act-edit" data-id="${escapeHtml(acc.id)}">编辑</button>
            <button class="btn btn-xs btn-danger-ghost act-delete" data-id="${escapeHtml(acc.id)}">删除</button>
          </td>
        </tr>
      `;
    })
    .join("");

  return `
    <div class="table-wrap">
      <table class="quota-table">
        <thead>
          <tr>
            <th>平台</th>
            <th>账号名称</th>
            <th>套餐/类型</th>
            <th>状态</th>
            <th>核心额度 / 余额</th>
            <th>重置倒计时</th>
            <th>最近更新</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
  `;
}

function bindCardEvents() {
  document.querySelectorAll(".act-refresh").forEach((btn) =>
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      refreshSingleAccount(btn.dataset.id);
    })
  );
  document.querySelectorAll(".act-detail").forEach((btn) =>
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openDetailDrawer(btn.dataset.id);
    })
  );
  document.querySelectorAll(".act-edit").forEach((btn) =>
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openEditAccountModal(btn.dataset.id);
    })
  );
  document.querySelectorAll(".act-delete").forEach((btn) =>
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      deleteAccount(btn.dataset.id);
    })
  );
}

// --- Actions ---

async function refreshSingleAccount(id) {
  toast("正在刷新该账号...");
  try {
    await api(`/api/accounts/${encodeURIComponent(id)}/refresh`, { method: "POST", body: "{}" });
    await loadDashboard(true);
    toast("刷新完成");
  } catch (err) {
    toast(`刷新失败: ${err.message}`, "err");
  }
}

async function refreshAllAccounts() {
  const label = document.getElementById("refreshAllLabel");
  label.textContent = "↻ 刷新中...";
  try {
    const res = await api("/api/refresh-all", { method: "POST", body: "{}" });
    await loadDashboard(true);
    toast(`已并发刷新 ${res.refreshed} 个账号`);
  } catch (err) {
    toast(`全部刷新失败: ${err.message}`, "err");
  } finally {
    label.textContent = "↻ 全部刷新";
  }
}

async function deleteAccount(id) {
  const acc = (state.dashboard?.accounts || []).find((a) => a.id === id);
  if (!confirm(`确定删除账号「${acc?.label || id}」吗？`)) return;
  try {
    await api(`/api/accounts/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (state.drawerAccountId === id) closeOverlay("detailDrawerBackdrop");
    await loadDashboard(true);
    toast("账号已删除");
  } catch (err) {
    toast(`删除失败: ${err.message}`, "err");
  }
}

// --- Add / Edit Account Modal ---

function openAddAccountModal(defaultProvider = "codex") {
  document.getElementById("editAccountId").value = "";
  document.getElementById("accountModalTitle").textContent = "添加 Agent 账号";
  document.getElementById("providerPickerSection").classList.remove("hidden");
  document.getElementById("providerSearchInput").value = "";
  document.getElementById("accLabel").value = "";
  document.getElementById("accGroupTag").value = "";
  document.getElementById("accPollInterval").value = state.dashboard?.settings?.global_poll_interval_sec || 120;
  document.getElementById("accWarningThreshold").value = state.dashboard?.settings?.warning_used_percent || 75;
  document.getElementById("accNotes").value = "";
  document.getElementById("accTestNow").checked = true;

  selectProviderInModal(defaultProvider);
  openOverlay("accountModalBackdrop");
}

function openEditAccountModal(id) {
  const acc = (state.dashboard?.accounts || []).find((a) => a.id === id);
  if (!acc) return;
  document.getElementById("editAccountId").value = acc.id;
  document.getElementById("accountModalTitle").textContent = `编辑账号 · ${acc.label}`;
  document.getElementById("providerPickerSection").classList.add("hidden");

  selectProviderInModal(acc.provider, acc);
  document.getElementById("accLabel").value = acc.label;
  document.getElementById("accGroupTag").value = acc.group_tag || "";
  document.getElementById("accAuthMode").value = acc.auth_mode || "token";
  document.getElementById("accPollInterval").value = acc.poll_interval_sec || 120;
  document.getElementById("accWarningThreshold").value = acc.warning_threshold || 75;
  document.getElementById("accNotes").value = acc.notes || "";
  renderDynamicProviderFields(acc.provider, acc.auth_mode, acc);
  openOverlay("accountModalBackdrop");
}

function renderProviderPickerGrid(filterText = "") {
  const q = filterText.trim().toLowerCase();
  const grid = document.getElementById("providerPickerGrid");
  const list = state.providers.filter(
    (p) =>
      !q ||
      p.name.toLowerCase().includes(q) ||
      p.id.toLowerCase().includes(q) ||
      p.short_name.toLowerCase().includes(q)
  );
  grid.innerHTML = list
    .map(
      (p) => `
      <button type="button" class="provider-option ${state.selectedProviderId === p.id ? "selected" : ""}" data-pid="${escapeHtml(p.id)}">
        <div class="provider-opt-top">
          <span class="chip-dot" style="background:${escapeHtml(p.color)}"></span>
          <span>${escapeHtml(p.short_name)}</span>
        </div>
        <div class="provider-opt-badge">${escapeHtml(p.badge)}</div>
      </button>
    `
    )
    .join("");
  grid.querySelectorAll(".provider-option").forEach((btn) => {
    btn.addEventListener("click", () => selectProviderInModal(btn.dataset.pid));
  });
}

function selectProviderInModal(providerId, existingAcc = null) {
  state.selectedProviderId = providerId;
  renderProviderPickerGrid(document.getElementById("providerSearchInput").value);
  const spec = state.providerMap[providerId];
  if (!spec) return;

  const hintEl = document.getElementById("providerDocHint");
  if (spec.doc_hint) {
    hintEl.textContent = spec.doc_hint;
    hintEl.classList.remove("hidden");
  } else {
    hintEl.classList.add("hidden");
  }

  const modeSelect = document.getElementById("accAuthMode");
  modeSelect.innerHTML = (spec.auth_modes || [])
    .map((m) => `<option value="${escapeHtml(m.id)}">${escapeHtml(m.label)}</option>`)
    .join("");

  const activeMode = existingAcc?.auth_mode || spec.auth_modes?.[0]?.id || "token";
  modeSelect.value = activeMode;
  modeSelect.onchange = () => renderDynamicProviderFields(providerId, modeSelect.value, existingAcc);
  renderDynamicProviderFields(providerId, activeMode, existingAcc);
}

function buildFieldHtml(field, value, isCredential) {
  const prefix = isCredential ? "cred" : "cfg";
  const val = value !== undefined && value !== null ? value : field.default ?? "";
  const reqMark = field.required ? '<span class="req">*</span>' : "";
  const helpHtml = field.help_text ? `<div class="hint-text">${escapeHtml(field.help_text)}</div>` : "";

  if (field.field_type === "select") {
    return `
      <div class="field">
        <label class="field-label">${escapeHtml(field.label)} ${reqMark}</label>
        <select data-kind="${prefix}" data-name="${escapeHtml(field.name)}">
          ${(field.options || [])
            .map(
              (o) => `<option value="${escapeHtml(o.value)}" ${String(val) === String(o.value) ? "selected" : ""}>${escapeHtml(o.label)}</option>`
            )
            .join("")}
        </select>
        ${helpHtml}
      </div>
    `;
  }

  if (field.field_type === "textarea") {
    return `
      <div class="field dropzone-wrap">
        <label class="field-label">${escapeHtml(field.label)} ${reqMark}</label>
        <textarea rows="4" data-kind="${prefix}" data-name="${escapeHtml(field.name)}" placeholder="${escapeHtml(field.placeholder || "")}">${escapeHtml(val)}</textarea>
        <label class="file-upload-btn">
          <span>📁 从本地选择 JSON 文件填入</span>
          <input type="file" accept=".json,application/json" class="hidden file-fill-input" data-target="${escapeHtml(field.name)}" />
        </label>
        ${helpHtml}
      </div>
    `;
  }

  const inputType =
    field.field_type === "password"
      ? "password"
      : field.field_type === "number"
      ? "number"
      : "text";

  return `
    <div class="field">
      <label class="field-label">${escapeHtml(field.label)} ${reqMark}</label>
      <input type="${inputType}" step="any" data-kind="${prefix}" data-name="${escapeHtml(field.name)}" value="${escapeHtml(val)}" placeholder="${escapeHtml(field.placeholder || "")}" />
      ${helpHtml}
    </div>
  `;
}

function renderDynamicProviderFields(providerId, authMode, existingAcc = null) {
  const spec = state.providerMap[providerId];
  if (!spec) return;

  const credWrap = document.getElementById("dynamicCredentialFields");
  const cfgWrap = document.getElementById("dynamicConfigFields");
  const maskedCreds = existingAcc?.credentials_masked || {};
  const existingCfg = existingAcc?.config || {};

  const visibleCreds = (spec.credential_fields || []).filter(
    (f) => !f.auth_modes?.length || f.auth_modes.includes(authMode)
  );
  credWrap.innerHTML = visibleCreds
    .map((f) => {
      const prefill = existingAcc ? maskedCreds[f.name] || "" : f.default ?? "";
      return buildFieldHtml(f, prefill, true);
    })
    .join("");

  cfgWrap.innerHTML = (spec.config_fields || [])
    .map((f) => {
      const prefill = existingCfg[f.name] !== undefined ? existingCfg[f.name] : f.default ?? "";
      return buildFieldHtml(f, prefill, false);
    })
    .join("");

  // Bind local file-to-textarea helper
  credWrap.querySelectorAll(".file-fill-input").forEach((inp) => {
    inp.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const text = await file.text();
      const targetTa = credWrap.querySelector(`textarea[data-name="${inp.dataset.target}"]`);
      if (targetTa) targetTa.value = text;
      toast(`已载入 ${file.name}`);
    });
  });
}

async function handleSaveAccount(e) {
  e.preventDefault();
  const editId = document.getElementById("editAccountId").value.trim();
  const provider = state.selectedProviderId;
  const authMode = document.getElementById("accAuthMode").value;
  const credentials = {};
  const config = {};

  document.querySelectorAll("#dynamicCredentialFields [data-kind='cred']").forEach((el) => {
    credentials[el.dataset.name] = el.value;
  });
  document.querySelectorAll("#dynamicConfigFields [data-kind='cfg']").forEach((el) => {
    if (el.value !== "") config[el.dataset.name] = el.value;
  });

  const payload = {
    provider,
    label: document.getElementById("accLabel").value.trim(),
    group_tag: document.getElementById("accGroupTag").value.trim(),
    auth_mode: authMode,
    credentials,
    config,
    poll_interval_sec: Number(document.getElementById("accPollInterval").value || 120),
    warning_threshold: Number(document.getElementById("accWarningThreshold").value || 75),
    notes: document.getElementById("accNotes").value.trim(),
    test_now: document.getElementById("accTestNow").checked,
  };

  const btn = document.getElementById("btnSaveAccount");
  btn.disabled = true;
  btn.textContent = "保存并探测中...";

  try {
    if (editId) {
      await api(`/api/accounts/${encodeURIComponent(editId)}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      toast("账号已更新");
    } else {
      await api("/api/accounts", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      toast("账号添加成功");
    }
    closeOverlay("accountModalBackdrop");
    await loadDashboard(true);
  } catch (err) {
    toast(`保存失败: ${err.message}`, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "保存账号";
  }
}

// --- Batch Import ---

function populateBatchProviderSelect() {
  const sel = document.getElementById("batchProvider");
  sel.innerHTML = state.providers
    .filter((p) => p.supports_batch)
    .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`)
    .join("");
}

async function handleBatchSubmit() {
  const provider = document.getElementById("batchProvider").value;
  const groupTag = document.getElementById("batchGroupTag").value.trim() || "批量导入";
  const format = document.getElementById("batchFormat").value;
  const lines = document
    .getElementById("batchTextarea")
    .value.split("\n")
    .map((l) => l.trim())
    .filter(Boolean);

  if (!lines.length) {
    toast("请先输入至少一条账号信息", "err");
    return;
  }

  const items = lines.map((line, idx) => {
    const commaIdx = line.indexOf(",");
    const label = commaIdx > 0 ? line.slice(0, commaIdx).trim() : `${provider} #${idx + 1}`;
    const secret = commaIdx > 0 ? line.slice(commaIdx + 1).trim() : line;
    if (format === "paths") {
      return { label, auth_mode: "file", credentials: { auth_file_path: secret } };
    }
    const fieldName = ["codex", "gemini_cli", "hermes", "claude_code"].includes(provider)
      ? "access_token"
      : "api_key";
    return { label, auth_mode: "token", credentials: { [fieldName]: secret } };
  });

  const btn = document.getElementById("btnSubmitBatch");
  btn.disabled = true;
  try {
    const res = await api("/api/accounts/batch", {
      method: "POST",
      body: JSON.stringify({ provider, group_tag: groupTag, items, test_now: true }),
    });
    closeOverlay("batchModalBackdrop");
    document.getElementById("batchTextarea").value = "";
    await loadDashboard(true);
    toast(`成功批量导入 ${res.created_count} 个账号`);
  } catch (err) {
    toast(`批量导入失败: ${err.message}`, "err");
  } finally {
    btn.disabled = false;
  }
}

// --- Local Discovery ---

async function openDiscoverModal() {
  openOverlay("discoverModalBackdrop");
  await scanLocalCredentials();
}

async function scanLocalCredentials() {
  const listEl = document.getElementById("discoverList");
  const summaryEl = document.getElementById("discoverSummaryText");
  const extra = document.getElementById("discoverExtraPaths").value.trim();
  listEl.innerHTML = `<div class="hint-text">正在扫描本机 CLI 登录态与环境变量...</div>`;
  try {
    const data = await api(`/api/discover?extra_paths=${encodeURIComponent(extra)}`);
    const cands = data.candidates || [];
    state.discoveredCandidates = cands;
    if (!cands.length) {
      listEl.innerHTML = `<div class="hint-text">未检测到本地 CLI 凭证文件或常见环境变量。你可以填写额外目录重试，或手动添加账号。</div>`;
      summaryEl.textContent = "未发现可用凭证";
      return;
    }
    listEl.innerHTML = cands
      .map((c) => {
        const spec = state.providerMap[c.provider] || {};
        return `
          <label class="discover-item">
            <div class="discover-item-left">
              <input type="checkbox" class="disc-chk" value="${escapeHtml(c.candidate_id)}" ${c.already_imported ? "disabled" : "checked"} />
              <div>
                <div>
                  <strong>${escapeHtml(c.suggested_label)}</strong>
                  <span class="plan-tag">${escapeHtml(spec.short_name || c.provider)}</span>
                  ${c.already_imported ? `<span class="plan-tag" style="color:var(--emerald)">已导入</span>` : ""}
                </div>
                <div class="discover-ref">${escapeHtml(c.source_ref)} · ${escapeHtml(c.masked_secret)}</div>
              </div>
            </div>
          </label>
        `;
      })
      .join("");
    const importable = cands.filter((c) => !c.already_imported).length;
    summaryEl.textContent = `共发现 ${cands.length} 项凭证，其中 ${importable} 项可导入`;
  } catch (err) {
    listEl.innerHTML = `<div class="error-box">扫描失败: ${escapeHtml(err.message)}</div>`;
  }
}

async function importSelectedLocal() {
  const ids = Array.from(document.querySelectorAll(".disc-chk:checked")).map((c) => c.value);
  if (!ids.length) {
    toast("没有勾选需要导入的新凭证", "err");
    return;
  }
  const extra = document.getElementById("discoverExtraPaths").value.trim();
  try {
    const res = await api("/api/discover/import", {
      method: "POST",
      body: JSON.stringify({ candidate_ids: ids, extra_paths: extra, test_now: true }),
    });
    closeOverlay("discoverModalBackdrop");
    await loadDashboard(true);
    toast(`已导入 ${res.imported_count} 个本机账号`);
  } catch (err) {
    toast(`导入失败: ${err.message}`, "err");
  }
}

// --- Detail Drawer + SVG Trend Chart ---

async function openDetailDrawer(accountId) {
  state.drawerAccountId = accountId;
  openOverlay("detailDrawerBackdrop");
  await renderDrawerContent(accountId);
}

function buildTrendSvg(history) {
  if (!history || history.length < 2) {
    return `<div class="hint-text">暂无足够的历史采样点（需至少 2 次轮询记录）。</div>`;
  }
  const hasPct = history.some((h) => h.primary_used_percent !== null && h.primary_used_percent !== undefined);
  const values = history.map((h) =>
    hasPct ? Number(h.primary_used_percent ?? 0) : Number(h.primary_balance ?? 0)
  );
  const minV = hasPct ? 0 : Math.min(...values) * 0.9;
  const maxV = hasPct ? 100 : Math.max(...values, 1) * 1.1;
  const span = Math.max(1e-6, maxV - minV);
  const w = 460;
  const h = 115;
  const pad = 12;

  const pts = values.map((v, idx) => {
    const x = pad + (idx / Math.max(1, values.length - 1)) * (w - pad * 2);
    const y = h - pad - ((v - minV) / span) * (h - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const areaPts = `${pad},${h - pad} ${pts.join(" ")} ${w - pad},${h - pad}`;
  const lastVal = values[values.length - 1];
  const unitLabel = hasPct ? `${lastVal.toFixed(1)}% 已用` : `${lastVal.toFixed(2)} ${history[history.length - 1].currency || ""}`;

  return `
    <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:6px;color:var(--text-muted)">
      <span>${hasPct ? "主窗口用量趋势 (0% - 100%)" : "余额变化趋势"}</span>
      <strong style="color:var(--sky)">最新: ${escapeHtml(unitLabel)}</strong>
    </div>
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="115" style="display:block;background:var(--bg-card);border-radius:8px;border:1px solid var(--border)">
      <polygon points="${areaPts}" fill="rgba(56,189,248,0.16)" />
      <polyline points="${pts.join(" ")}" fill="none" stroke="#38bdf8" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
  `;
}

async function renderDrawerContent(accountId) {
  const acc = (state.dashboard?.accounts || []).find((a) => a.id === accountId);
  if (!acc) return;
  const spec = state.providerMap[acc.provider] || {};
  const snap = acc.snapshot || {};

  document.getElementById("drawerProviderTag").textContent = spec.name || acc.provider;
  document.getElementById("drawerAccountTitle").textContent = acc.label;
  document.getElementById("btnDrawerRefresh").onclick = () => refreshSingleAccount(acc.id);
  document.getElementById("btnDrawerEdit").onclick = () => {
    closeOverlay("detailDrawerBackdrop");
    openEditAccountModal(acc.id);
  };

  let history = [];
  try {
    const hRes = await api(`/api/accounts/${encodeURIComponent(acc.id)}/history?limit=40`);
    history = hRes.history || [];
  } catch (_) {}

  const manualControlsHtml = spec.supports_manual_update
    ? `
      <div class="drawer-section">
        <h4>手动计量 / 快捷更新</h4>
        <div class="manual-controls">
          <button class="btn btn-sm btn-secondary" onclick="manualUpdate('${escapeHtml(acc.id)}', {delta: 1})">+1 次使用</button>
          <button class="btn btn-sm btn-secondary" onclick="manualUpdate('${escapeHtml(acc.id)}', {delta: 10})">+10 次使用</button>
          <button class="btn btn-sm btn-ghost" onclick="manualUpdate('${escapeHtml(acc.id)}', {reset: true})">清零当前窗口</button>
        </div>
      </div>
    `
    : "";

  const credsMaskedRows = Object.entries(acc.credentials_masked || {})
    .filter(([, v]) => v)
    .map(([k, v]) => `<div><code>${escapeHtml(k)}</code>: <span class="sensitive">${escapeHtml(v)}</span></div>`)
    .join("");

  document.getElementById("drawerBody").innerHTML = `
    <div class="drawer-section">
      <h4>账号概览</h4>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;font-size:12.5px">
        <div>状态: <span class="status-pill status-${escapeHtml(snap.status || "unknown")}">${escapeHtml(STATUS_LABELS[snap.status] || snap.status || "未知")}</span></div>
        <div>套餐: <strong>${escapeHtml(snap.plan || "--")}</strong></div>
        <div>认证方式: <code>${escapeHtml(acc.auth_mode)}</code></div>
        <div>轮询间隔: <strong>${acc.poll_interval_sec}s</strong></div>
        <div style="grid-column:span 2">账号标识: <span class="sensitive">${escapeHtml(snap.account_identity || "--")}</span></div>
        ${acc.notes ? `<div style="grid-column:span 2;color:var(--text-muted)">备注: ${escapeHtml(acc.notes)}</div>` : ""}
      </div>
      ${credsMaskedRows ? `<div style="margin-top:8px;font-size:12px;color:var(--text-dim)">${credsMaskedRows}</div>` : ""}
    </div>

    <div class="drawer-section">
      <h4>历史波动趋势 (${history.length} 次采样)</h4>
      ${buildTrendSvg(history)}
    </div>

    ${manualControlsHtml}

    <div class="drawer-section">
      <h4>完整响应快照（已自动脱敏）</h4>
      <pre class="raw-pre">${escapeHtml(JSON.stringify(snap.raw_redacted || {}, null, 2))}</pre>
    </div>
  `;
}

window.manualUpdate = async function (accountId, body) {
  try {
    await api(`/api/accounts/${encodeURIComponent(accountId)}/manual-update`, {
      method: "POST",
      body: JSON.stringify(body),
    });
    await loadDashboard(true);
    toast("计数已更新");
  } catch (err) {
    toast(`更新失败: ${err.message}`, "err");
  }
};

// --- Settings ---

async function openSettingsModal() {
  const s = state.dashboard?.settings || {};
  document.getElementById("setGlobalPoll").value = s.global_poll_interval_sec ?? 120;
  document.getElementById("setUiRefresh").value = s.auto_refresh_ui_sec ?? 30;
  document.getElementById("setWarnPct").value = s.warning_used_percent ?? 75;
  document.getElementById("setCritPct").value = s.critical_used_percent ?? 90;
  document.getElementById("setLowCny").value = s.low_balance_cny ?? 10;
  document.getElementById("setLowUsd").value = s.low_balance_usd ?? 2;
  openOverlay("settingsModalBackdrop");
  await refreshSystemInfoBox();
}

async function refreshSystemInfoBox() {
  const infoEl = document.getElementById("systemInfoText");
  const autoEl = document.getElementById("autostartStatusText");
  const btn = document.getElementById("btnToggleAutostart");
  if (!infoEl || !autoEl || !btn) return;
  try {
    const info = await api("/api/system/info");
    infoEl.innerHTML = `版本 <code>v${escapeHtml(info.version)}</code> · 系统 <code>${escapeHtml(info.system)}/${escapeHtml(info.arch)}</code><br/>数据目录: <code>${escapeHtml(info.db_path)}</code>`;
    const as = info.autostart || {};
    if (!as.supported) {
      autoEl.textContent = "开机自启：当前系统不支持";
      btn.disabled = true;
    } else {
      btn.disabled = false;
      const on = Boolean(as.enabled);
      autoEl.textContent = `开机自启 (${as.platform})：${on ? "已开启" : "未开启"}`;
      btn.textContent = on ? "关闭开机自启" : "开启开机自启";
      btn.dataset.enabled = String(on);
    }
  } catch (err) {
    infoEl.textContent = `读取系统信息失败: ${err.message}`;
  }
}

async function handleToggleAutostart() {
  const btn = document.getElementById("btnToggleAutostart");
  const currentlyOn = btn.dataset.enabled === "true";
  btn.disabled = true;
  try {
    await api("/api/system/autostart", {
      method: "POST",
      body: JSON.stringify({ enabled: !currentlyOn, tray_mode: true }),
    });
    await refreshSystemInfoBox();
    toast(!currentlyOn ? "已开启开机自启" : "已关闭开机自启");
  } catch (err) {
    toast(`设置开机自启失败: ${err.message}`, "err");
  } finally {
    btn.disabled = false;
  }
}

async function handleSaveSettings(e) {
  e.preventDefault();
  try {
    await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({
        global_poll_interval_sec: Number(document.getElementById("setGlobalPoll").value),
        auto_refresh_ui_sec: Number(document.getElementById("setUiRefresh").value),
        warning_used_percent: Number(document.getElementById("setWarnPct").value),
        critical_used_percent: Number(document.getElementById("setCritPct").value),
        low_balance_cny: Number(document.getElementById("setLowCny").value),
        low_balance_usd: Number(document.getElementById("setLowUsd").value),
      }),
    });
    closeOverlay("settingsModalBackdrop");
    await loadDashboard(true);
    toast("设置已保存");
  } catch (err) {
    toast(`保存失败: ${err.message}`, "err");
  }
}

// --- Overlay Helpers & Event Wiring ---

function openOverlay(id) {
  document.getElementById(id).classList.remove("hidden");
}

function closeOverlay(id) {
  document.getElementById(id).classList.add("hidden");
  if (id === "detailDrawerBackdrop") state.drawerAccountId = null;
}

function initEventListeners() {
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeOverlay(btn.dataset.close));
  });
  document.querySelectorAll(".modal-backdrop, .drawer-backdrop").forEach((el) => {
    el.addEventListener("click", (e) => {
      if (e.target === el) closeOverlay(el.id);
    });
  });

  document.getElementById("btnAddAccount").addEventListener("click", () => openAddAccountModal("codex"));
  document.getElementById("btnEmptyAdd").addEventListener("click", () => openAddAccountModal("codex"));
  document.getElementById("btnBatchImport").addEventListener("click", () => openOverlay("batchModalBackdrop"));
  document.getElementById("btnDiscover").addEventListener("click", openDiscoverModal);
  document.getElementById("btnEmptyDiscover").addEventListener("click", openDiscoverModal);
  document.getElementById("btnBannerDiscover").addEventListener("click", openDiscoverModal);
  document.getElementById("btnRescanLocal").addEventListener("click", scanLocalCredentials);
  document.getElementById("btnImportSelected").addEventListener("click", importSelectedLocal);
  document.getElementById("btnRefreshAll").addEventListener("click", refreshAllAccounts);
  document.getElementById("btnSubmitBatch").addEventListener("click", handleBatchSubmit);
  document.getElementById("btnSettings").addEventListener("click", openSettingsModal);
  document.getElementById("btnToggleAutostart").addEventListener("click", handleToggleAutostart);
  document.getElementById("settingsForm").addEventListener("submit", handleSaveSettings);
  document.getElementById("accountForm").addEventListener("submit", handleSaveAccount);

  document.getElementById("providerSearchInput").addEventListener("input", (e) => {
    renderProviderPickerGrid(e.target.value);
  });

  const triggerLoadDemo = async () => {
    await api("/api/demo/load", { method: "POST", body: "{}" });
    await loadDashboard(true);
    toast("已加载多平台多账号演示数据");
  };
  document.getElementById("btnDemoToggle").addEventListener("click", triggerLoadDemo);
  document.getElementById("btnEmptyDemo").addEventListener("click", triggerLoadDemo);
  document.getElementById("btnClearDemo").addEventListener("click", async () => {
    await api("/api/demo/clear", { method: "POST", body: "{}" });
    await loadDashboard(true);
    toast("已清除演示数据");
  });

  document.getElementById("btnPrivacyToggle").addEventListener("click", () => applyPrivacy(!state.privacyMode));
  document.getElementById("btnThemeToggle").addEventListener("click", () =>
    applyTheme(state.theme === "dark" ? "light" : "dark")
  );

  // Category tabs
  document.querySelectorAll("#categoryTabs .tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#categoryTabs .tab-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.category = btn.dataset.cat;
      state.providerFilter = "all";
      renderProviderChips();
      renderAccounts();
    });
  });

  // View switcher
  document.querySelectorAll(".view-btn").forEach((btn) => {
    if (btn.dataset.view === state.viewMode) btn.classList.add("active");
    else btn.classList.remove("active");
    btn.addEventListener("click", () => {
      document.querySelectorAll(".view-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.viewMode = btn.dataset.view;
      localStorage.setItem("aqm_view", state.viewMode);
      renderAccounts();
    });
  });

  document.getElementById("searchInput").addEventListener("input", (e) => {
    state.search = e.target.value;
    renderAccounts();
  });

  document.getElementById("statusFilter").addEventListener("change", (e) => {
    state.statusFilter = e.target.value;
    renderAccounts();
  });
}

function startTimers() {
  setInterval(() => {
    // Tick live reset countdowns
    document.querySelectorAll(".countdown-el[data-reset-at]").forEach((el) => {
      el.textContent = formatCountdown(el.dataset.resetAt);
    });

    // Tick UI auto-refresh countdown
    state.countdownSec -= 1;
    if (state.countdownSec <= 0) {
      state.countdownSec = state.uiRefreshSec;
      loadDashboard(true);
    }
    document.getElementById("pollCountdownText").textContent = `自动同步: ${state.countdownSec}s`;
  }, 1000);
}

async function boot() {
  applyTheme(state.theme);
  applyPrivacy(state.privacyMode);
  initEventListeners();
  await loadProviders();
  await loadDashboard();
  startTimers();
}

boot();
