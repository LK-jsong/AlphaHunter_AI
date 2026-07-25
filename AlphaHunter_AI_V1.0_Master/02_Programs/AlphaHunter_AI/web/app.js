const state = {
  payload: null,
  rating: "ALL",
  risk: 100,
  liquidity: 0,
  search: "",
  sort: { key: "net", direction: "desc" },
  selectedId: null,
  currentRunId: null,
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatNumber(value, digits = 1) {
  return Number(value || 0).toLocaleString("ja-JP", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function formatMoney(value) {
  return `$${formatNumber(value, 2)}`;
}

function formatVolume(value) {
  const number = Number(value || 0);
  if (number >= 1_000_000) return `${formatNumber(number / 1_000_000, 2)}M`;
  if (number >= 1_000) return `${formatNumber(number / 1_000, 0)}K`;
  return formatNumber(number, 0);
}

function formatScanDatetime(value) {
  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) return String(value || "—").replace("T", " ");
  return timestamp.toLocaleString("ja-JP", { hour12: false });
}

function showToast(message, isError = false) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.toggle("error", isError);
  toast.classList.add("show");
  window.setTimeout(() => toast.classList.remove("show"), 2600);
}

function filteredRows() {
  if (!state.payload) return [];
  const query = state.search.trim().toUpperCase();
  const rows = state.payload.results.filter((row) => {
    if (state.rating !== "ALL" && row.rating !== state.rating) return false;
    if (row.risk > state.risk) return false;
    if (row.dollar_volume < state.liquidity) return false;
    if (query && !`${row.ticker} ${row.company_name}`.toUpperCase().includes(query)) return false;
    return true;
  });
  const { key, direction } = state.sort;
  return rows.sort((a, b) => {
    const left = a[key];
    const right = b[key];
    const comparison = typeof left === "string"
      ? left.localeCompare(right, "ja")
      : Number(left) - Number(right);
    return direction === "asc" ? comparison : -comparison;
  });
}

function renderSummary() {
  const summary = state.payload.summary;
  $("#summary-targets").textContent = summary.targets.toLocaleString("ja-JP");
  $("#summary-added").textContent = summary.added.toLocaleString("ja-JP");
  $("#summary-removed").textContent = summary.removed.toLocaleString("ja-JP");
  $("#summary-evaluated").textContent = summary.evaluated.toLocaleString("ja-JP");
  $("#notice-added").textContent = summary.added.toLocaleString("ja-JP");
  $("#notice-removed").textContent = summary.removed.toLocaleString("ja-JP");
  const timestamp = new Date(state.payload.updated_at);
  $("#updated-at").textContent = Number.isNaN(timestamp.getTime())
    ? `${state.payload.updated_at} 更新`
    : `${timestamp.toLocaleString("ja-JP", { hour12: false })} 更新`;
}

function renderThresholds() {
  const thresholds = state.payload.thresholds;
  $("#threshold-max-price").value = thresholds.max_price ?? "";
  $("#threshold-context").textContent = state.payload.is_historical
    ? `履歴 #${state.payload.run_id} の設定値`
    : state.payload.run_id
      ? `前回スキャン #${state.payload.run_id} の設定値`
      : "初期設定値";
}

function renderHistory() {
  const select = $("#history-select");
  const history = state.payload.history || [];
  if (!history.length) {
    select.innerHTML = '<option value="">履歴なし</option>';
    select.disabled = true;
    $("#previous-run").disabled = true;
    $("#next-run").disabled = true;
    $("#ranking-run-context").textContent = "今回 · 未保存";
    return;
  }
  select.disabled = false;
  select.innerHTML = history.map((run, index) => {
    const label = `${index === 0 ? "最新 · " : ""}#${run.run_id} ${formatScanDatetime(run.scan_datetime)} · ${run.target_count}銘柄`;
    return `<option value="${run.run_id}" ${run.run_id === state.payload.run_id ? "selected" : ""}>${escapeHtml(label)}</option>`;
  }).join("");
  const index = history.findIndex((run) => run.run_id === state.payload.run_id);
  $("#previous-run").disabled = index < 0 || index >= history.length - 1;
  $("#next-run").disabled = index <= 0;
  const selected = history[index];
  const context = index === 0 ? "今回" : index === 1 ? "前回" : `${index}回前`;
  $("#ranking-run-context").textContent = selected
    ? `${context} · #${selected.run_id} · ${formatScanDatetime(selected.scan_datetime)}`
    : "今回 · 未保存";
}

function renderTable() {
  const rows = filteredRows();
  const body = $("#results-body");
  body.innerHTML = rows.map((row, index) => `
    <tr data-stock-id="${row.stock_id}" data-testid="result-row" class="${row.stock_id === state.selectedId ? "selected" : ""}" tabindex="0">
      <td class="rank">${index + 1}</td>
      <td class="ticker-cell"><strong>${escapeHtml(row.ticker)}</strong><small>${escapeHtml(row.company_name)}</small></td>
      <td class="numeric">${formatMoney(row.price)}</td>
      <td class="numeric score-alpha">${formatNumber(row.alpha)}</td>
      <td class="numeric score-risk">${formatNumber(row.risk)}</td>
      <td class="numeric score-net">${formatNumber(row.net)}</td>
      <td class="numeric">${formatVolume(row.dollar_volume)}</td>
      <td><span class="badge rating-${escapeHtml(row.rating)}">${escapeHtml(row.rating)}</span></td>
      <td><span class="badge status-badge ${row.status === "新規" ? "new" : ""}">${escapeHtml(row.status)}</span></td>
    </tr>
  `).join("");

  $("#empty-state").hidden = rows.length > 0;
  $("#result-count").textContent = `${rows.length.toLocaleString("ja-JP")} 銘柄`;
  $("#range-label").textContent = rows.length
    ? `全 ${rows.length.toLocaleString("ja-JP")} 件中 1–${rows.length.toLocaleString("ja-JP")} 件を表示`
    : "0 件";

  $$('[data-testid="result-row"]').forEach((element) => {
    const select = () => selectRow(Number(element.dataset.stockId));
    element.addEventListener("click", select);
    element.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") select();
    });
  });
}

function checkItem(ok, label) {
  return `<div class="check-item"><span class="check-mark"><svg aria-hidden="true"><use href="#icon-check"/></svg></span><span>${escapeHtml(label)}</span></div>`;
}

function renderDetail(row) {
  const container = $("#detail-content");
  if (!row) {
    $("#detail-title").textContent = "銘柄詳細";
    container.innerHTML = '<div class="detail-empty">ランキングから銘柄を選択してください</div>';
    return;
  }
  $("#detail-title").textContent = `${row.ticker} 詳細`;
  container.innerHTML = `
    <p class="company-subtitle">${escapeHtml(row.company_name)} · ${escapeHtml(row.exchange)}</p>
    <section class="detail-section">
      <h3>対象リスト</h3>
      <div class="detail-row"><span>追加日</span><strong>${escapeHtml(row.added_date)}</strong></div>
      <div class="detail-row"><span>最終適格日</span><strong>${escapeHtml(row.last_qualified_date)}</strong></div>
      <div class="detail-row"><span>スキャン日時</span><strong>${escapeHtml(formatScanDatetime(row.scan_datetime || state.payload.scan_datetime))}</strong></div>
      <div class="detail-row"><span>市場データ</span><strong>${escapeHtml(row.market_date || "—")}</strong></div>
    </section>
    <section class="detail-section">
      <h3>評価</h3>
      <div class="detail-score"><span>上昇期待</span><strong class="score-alpha">${formatNumber(row.alpha)}</strong></div>
      <div class="detail-score"><span>リスク</span><strong class="score-risk">${formatNumber(row.risk)}</strong></div>
      <div class="detail-score"><span>総合評価</span><strong class="score-net">${formatNumber(row.net)}</strong></div>
    </section>
    <section class="detail-section">
      <h3>除外チェック</h3>
      ${checkItem(row.checks.listed, "上場中")}
      ${checkItem(row.checks.warning_free, "警告なし")}
      ${checkItem(row.checks.data_current, "データ正常")}
    </section>
    <section class="detail-section">
      <h3>評価メモ</h3>
      <p class="explanation">${escapeHtml(row.explanation)}</p>
    </section>
  `;
}

function selectRow(stockId) {
  state.selectedId = stockId;
  const row = state.payload.results.find((item) => item.stock_id === stockId);
  renderTable();
  renderDetail(row);
  $("#detail-panel").classList.add("open");
}

async function loadDashboard({ runId = null, preserveSelection = false } = {}) {
  const query = runId ? `?run_id=${encodeURIComponent(runId)}` : "";
  const response = await fetch(`/api/scan-results${query}`, { cache: "no-store" });
  if (!response.ok) throw new Error("スキャン結果を取得できませんでした");
  state.payload = await response.json();
  state.currentRunId = state.payload.run_id;
  renderSummary();
  renderThresholds();
  renderHistory();
  const selected = preserveSelection
    ? state.payload.results.find((row) => row.stock_id === state.selectedId)
    : state.payload.results[0];
  state.selectedId = selected?.stock_id ?? null;
  renderTable();
  renderDetail(selected);
}

async function refreshTargets() {
  const button = $("#refresh-button");
  button.disabled = true;
  button.classList.add("loading");
  try {
    const requiredNumber = (selector, label) => {
      const raw = $(selector).value.trim();
      if (raw === "") throw new Error(`${label}を入力してください`);
      const value = Number(raw);
      if (!Number.isFinite(value) || value < 0) {
        throw new Error(`${label}は0以上の数値で入力してください`);
      }
      return value;
    };
    const maxPrice = $("#threshold-max-price").value.trim();
    const thresholds = {
      max_price: maxPrice === "" ? null : Number(maxPrice),
    };
    if (thresholds.max_price !== null && (!Number.isFinite(thresholds.max_price) || thresholds.max_price < 0)) {
      throw new Error("最高株価は0以上の数値で入力してください");
    }
    const response = await fetch("/api/scan-targets/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(thresholds),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "対象リストを更新できませんでした");
    await loadDashboard({ runId: result.run_id, preserveSelection: true });
    showToast(`更新完了：追加 ${result.added.length} / 除外 ${result.removed.length}`);
  } catch (error) {
    showToast(error.message, true);
  } finally {
    button.disabled = false;
    button.classList.remove("loading");
  }
}

function bindControls() {
  $$(".filter-chip").forEach((button) => {
    button.addEventListener("click", () => {
      state.rating = button.dataset.rating;
      $$(".filter-chip").forEach((chip) => chip.classList.toggle("active", chip === button));
      renderTable();
    });
  });
  $("#risk-filter").addEventListener("change", (event) => {
    state.risk = Number(event.target.value);
    renderTable();
  });
  $("#liquidity-filter").addEventListener("change", (event) => {
    state.liquidity = Number(event.target.value);
    renderTable();
  });
  $("#search-filter").addEventListener("input", (event) => {
    state.search = event.target.value;
    renderTable();
  });
  $$('th button[data-sort]').forEach((button) => {
    button.addEventListener("click", () => {
      const key = button.dataset.sort;
      state.sort = {
        key,
        direction: state.sort.key === key && state.sort.direction === "desc" ? "asc" : "desc",
      };
      renderTable();
    });
  });
  $("#refresh-button").addEventListener("click", refreshTargets);
  $("#history-select").addEventListener("change", async (event) => {
    try {
      await loadDashboard({ runId: Number(event.target.value) });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $("#previous-run").addEventListener("click", async () => {
    const history = state.payload.history || [];
    const index = history.findIndex((run) => run.run_id === state.payload.run_id);
    if (index >= 0 && index < history.length - 1) {
      try {
        await loadDashboard({ runId: history[index + 1].run_id });
      } catch (error) {
        showToast(error.message, true);
      }
    }
  });
  $("#next-run").addEventListener("click", async () => {
    const history = state.payload.history || [];
    const index = history.findIndex((run) => run.run_id === state.payload.run_id);
    if (index > 0) {
      try {
        await loadDashboard({ runId: history[index - 1].run_id });
      } catch (error) {
        showToast(error.message, true);
      }
    }
  });
  $("#detail-close").addEventListener("click", () => {
    state.selectedId = null;
    $("#detail-panel").classList.remove("open");
    renderTable();
    renderDetail(null);
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  bindControls();
  try {
    await loadDashboard();
  } catch (error) {
    showToast(error.message, true);
    $("#empty-state").hidden = false;
  }
});
