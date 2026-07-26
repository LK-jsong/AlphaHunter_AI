const state = {
  payload: null,
  rating: "ALL",
  risk: 100,
  liquidity: 0,
  search: "",
  sort: { key: "net", direction: "desc" },
  selectedId: null,
  currentRunId: null,
  targetPayload: null,
  targets: {
    page: 1,
    pageSize: 50,
    search: "",
    status: "ALL",
    sort: "net",
    direction: "desc",
  },
  signalPayload: null,
  signals: {
    page: 1,
    pageSize: 50,
    search: "",
    signalType: "ALL",
    status: "ALL",
    source: "ALL",
    sort: "signal_time",
    direction: "desc",
  },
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

function formatOptionalNumber(value) {
  return value === null || value === undefined ? "—" : formatNumber(value);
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

function renderTargetSummary() {
  const summary = state.targetPayload.summary;
  $("#target-summary-total").textContent = summary.targets.toLocaleString("ja-JP");
  $("#target-summary-new").textContent = summary.new.toLocaleString("ja-JP");
  $("#target-summary-continuing").textContent = summary.continuing.toLocaleString("ja-JP");
  $("#target-summary-evaluated").textContent = summary.evaluated.toLocaleString("ja-JP");
}

function renderTargetsTable() {
  const payload = state.targetPayload;
  if (!payload) return;
  const rows = payload.targets;
  $("#targets-body").innerHTML = rows.map((row) => `
    <tr data-testid="target-row">
      <td class="ticker-cell"><strong>${escapeHtml(row.ticker)}</strong></td>
      <td class="company-name" title="${escapeHtml(row.company_name)}">${escapeHtml(row.company_name)}</td>
      <td>${escapeHtml(row.exchange)}</td>
      <td class="numeric">${formatMoney(row.price)}</td>
      <td class="numeric">${formatVolume(row.dollar_volume)}</td>
      <td class="numeric score-net">${formatOptionalNumber(row.net)}</td>
      <td><span class="badge rating-${escapeHtml(row.rating)}">${escapeHtml(row.rating)}</span></td>
      <td><span class="badge status-badge ${row.status === "NEW" ? "new" : ""}">${row.status === "NEW" ? "新規" : "継続"}</span></td>
      <td>${escapeHtml(row.added_date)}</td>
      <td>${escapeHtml(row.last_qualified_date)}</td>
    </tr>
  `).join("");

  const pagination = payload.pagination;
  const start = pagination.total ? (pagination.page - 1) * pagination.page_size + 1 : 0;
  const end = Math.min(pagination.page * pagination.page_size, pagination.total);
  $("#targets-empty-state").hidden = rows.length > 0;
  $("#target-result-count").textContent = `${pagination.total.toLocaleString("ja-JP")} 銘柄`;
  $("#target-range-label").textContent = pagination.total
    ? `全 ${pagination.total.toLocaleString("ja-JP")} 件中 ${start.toLocaleString("ja-JP")}–${end.toLocaleString("ja-JP")} 件を表示`
    : "0 件";
  $("#target-page-label").textContent = `${pagination.page} / ${pagination.total_pages}`;
  $("#target-previous-page").disabled = pagination.page <= 1;
  $("#target-next-page").disabled = pagination.page >= pagination.total_pages;
}

async function loadTargets({ page = state.targets.page } = {}) {
  state.targets.page = page;
  const query = new URLSearchParams({
    page: String(state.targets.page),
    page_size: String(state.targets.pageSize),
    search: state.targets.search,
    status: state.targets.status,
    sort: state.targets.sort,
    direction: state.targets.direction,
  });
  const response = await fetch(`/api/scan-targets?${query}`, { cache: "no-store" });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "スキャン対象を取得できませんでした");
  state.targetPayload = payload;
  renderTargetSummary();
  renderTargetsTable();
}

function renderSignalSummary() {
  const summary = state.signalPayload.summary;
  $("#signal-summary-total").textContent = summary.total.toLocaleString("ja-JP");
  $("#signal-summary-open").textContent = summary.open.toLocaleString("ja-JP");
  $("#signal-summary-positive").textContent = summary.positive.toLocaleString("ja-JP");
  $("#signal-summary-risk").textContent = summary.risk.toLocaleString("ja-JP");
}

function renderSignalTypeOptions() {
  const select = $("#signal-type-filter");
  select.innerHTML = ["ALL", ...state.signalPayload.signal_types].map((type) => (
    `<option value="${escapeHtml(type)}" ${type === state.signals.signalType ? "selected" : ""}>${type === "ALL" ? "すべて" : escapeHtml(type)}</option>`
  )).join("");
}

function renderSignalsTable() {
  const payload = state.signalPayload;
  if (!payload) return;
  const riskTypes = new Set(["DOWNGRADE", "RISK_ALERT", "SCAN_HIGH_RISK"]);
  $("#signals-body").innerHTML = payload.signals.map((row) => {
    const ratingChange = row.from_rating
      ? `${escapeHtml(row.from_rating)} → ${escapeHtml(row.to_rating || "—")}`
      : escapeHtml(row.to_rating || "—");
    return `
      <tr data-testid="signal-row">
        <td>${escapeHtml(formatScanDatetime(row.signal_time))}</td>
        <td class="ticker-cell"><strong>${escapeHtml(row.ticker)}</strong><small>${escapeHtml(row.company_name)}</small></td>
        <td><span class="badge signal-type-badge ${riskTypes.has(row.signal_type) ? "risk" : ""}">${escapeHtml(row.signal_type)}</span></td>
        <td>${ratingChange}</td>
        <td class="numeric score-alpha">${formatOptionalNumber(row.alpha)}</td>
        <td class="numeric score-risk">${formatOptionalNumber(row.risk)}</td>
        <td class="numeric score-net">${formatOptionalNumber(row.net)}</td>
        <td class="numeric">${row.entry_reference_price === null ? "—" : formatMoney(row.entry_reference_price)}</td>
        <td><span class="badge ${row.status === "OPEN" ? "signal-status-open" : "status-badge"}">${escapeHtml(row.status)}</span></td>
        <td><span class="badge signal-source-badge">${row.source === "HISTORY" ? "評価変化" : "日次スキャン"}</span></td>
        <td class="signal-reason" title="${escapeHtml(row.reason)}">${escapeHtml(row.reason || "—")}</td>
      </tr>
    `;
  }).join("");

  const pagination = payload.pagination;
  const start = pagination.total ? (pagination.page - 1) * pagination.page_size + 1 : 0;
  const end = Math.min(pagination.page * pagination.page_size, pagination.total);
  $("#signals-empty-state").hidden = payload.signals.length > 0;
  $("#signal-result-count").textContent = `${pagination.total.toLocaleString("ja-JP")} 件`;
  $("#signal-range-label").textContent = pagination.total
    ? `全 ${pagination.total.toLocaleString("ja-JP")} 件中 ${start.toLocaleString("ja-JP")}–${end.toLocaleString("ja-JP")} 件を表示`
    : "0 件";
  $("#signal-page-label").textContent = `${pagination.page} / ${pagination.total_pages}`;
  $("#signal-previous-page").disabled = pagination.page <= 1;
  $("#signal-next-page").disabled = pagination.page >= pagination.total_pages;
}

async function loadSignals({ page = state.signals.page } = {}) {
  state.signals.page = page;
  const query = new URLSearchParams({
    page: String(state.signals.page),
    page_size: String(state.signals.pageSize),
    search: state.signals.search,
    signal_type: state.signals.signalType,
    status: state.signals.status,
    source: state.signals.source,
    sort: state.signals.sort,
    direction: state.signals.direction,
  });
  const response = await fetch(`/api/signals?${query}`, { cache: "no-store" });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "シグナルを取得できませんでした");
  state.signalPayload = payload;
  renderSignalSummary();
  renderSignalTypeOptions();
  renderSignalsTable();
}

async function renderRoute() {
  const requested = window.location.hash.slice(1);
  const view = ["targets", "signals"].includes(requested) ? requested : "results";
  const isTargets = view === "targets";
  const isSignals = view === "signals";
  const isResults = view === "results";
  $("#results").hidden = !isResults;
  $("#targets").hidden = !isTargets;
  $("#signals").hidden = !isSignals;
  const pageNames = { results: "スキャン結果", targets: "スキャン対象", signals: "シグナル" };
  const eyebrows = { results: "DAILY MARKET SCAN", targets: "SCAN UNIVERSE", signals: "SIGNAL MONITOR" };
  $("#page-title").textContent = pageNames[view];
  $("#page-eyebrow").textContent = eyebrows[view];
  document.title = `${pageNames[view]} | AlphaHunter AI`;
  $(".results-only").hidden = !isResults;
  $(".main-content").classList.toggle("full-width", !isResults);
  $("#detail-panel").classList.toggle("is-hidden", !isResults);
  $$('[data-view]').forEach((link) => {
    const active = link.dataset.view === view;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  if (isTargets && !state.targetPayload) {
    try {
      await loadTargets({ page: 1 });
    } catch (error) {
      showToast(error.message, true);
      $("#targets-empty-state").hidden = false;
    }
  }
  if (isSignals && !state.signalPayload) {
    try {
      await loadSignals({ page: 1 });
    } catch (error) {
      showToast(error.message, true);
      $("#signals-empty-state").hidden = false;
    }
  }
}

function checkItem(ok, label) {
  return `<div class="check-item"><span class="check-mark"><svg aria-hidden="true"><use href="#icon-check"/></svg></span><span>${escapeHtml(label)}</span></div>`;
}

function renderEvaluationItems(detail) {
  if (!detail?.evaluation_items?.length) {
    return '<div class="detail-inline-state">評価項目のデータがありません。</div>';
  }
  return detail.evaluation_items.map((item) => {
    const width = Math.max(0, Math.min(100, Number(item.score || 0)));
    const contribution = Number(item.contribution || 0);
    const contributionText = `${contribution >= 0 ? "+" : ""}${formatNumber(contribution, 2)}`;
    return `
      <article class="evaluation-item ${item.key === "risk_score" ? "risk-item" : ""}">
        <div class="evaluation-heading">
          <div><strong>${escapeHtml(item.label)}</strong><small>${escapeHtml(item.description)}</small></div>
          <div class="evaluation-value"><b>${formatNumber(item.score)}</b><span>${escapeHtml(item.result)}</span></div>
        </div>
        <div class="score-meter"><i style="width:${width}%"></i></div>
        <div class="evaluation-meta"><span>総合評価への寄与 ${contributionText}</span><span>重み ${formatNumber(Math.abs(item.weight) * 100, 0)}%</span></div>
        <p>${escapeHtml(item.reason)}</p>
      </article>
    `;
  }).join("");
}

function renderPriceChart(detail) {
  const rows = (detail?.price_history || []).filter((row) => Number.isFinite(Number(row.close)));
  const source = detail?.price_source;
  const sourceStatus = source?.status === "LIVE"
    ? source.cache_hit ? "キャッシュ" : "API取得"
    : "取得不可";
  const sourceMarkup = source ? `
    <div class="chart-source ${source.status === "UNAVAILABLE" ? "unavailable" : ""}" title="${escapeHtml(source.error || "")}">
      <span><i></i>外部データ：${escapeHtml(source.provider)}</span>
      <strong>${sourceStatus}${source.fetched_at ? ` · ${escapeHtml(formatScanDatetime(source.fetched_at))}` : ""}</strong>
    </div>
  ` : "";
  if (!rows.length) {
    return `${sourceMarkup}<div class="chart-empty">外部市場データを取得できませんでした。取得元の接続・権限を確認してください。</div>`;
  }
  const width = 360;
  const height = 190;
  const top = 14;
  const bottom = 30;
  const side = 10;
  const values = rows.map((row) => Number(row.close));
  let minimum = Math.min(...values);
  let maximum = Math.max(...values);
  if (minimum === maximum) {
    const padding = Math.max(maximum * 0.02, 0.01);
    minimum -= padding;
    maximum += padding;
  }
  const xAt = (index) => rows.length === 1
    ? width / 2
    : side + index * ((width - side * 2) / (rows.length - 1));
  const yAt = (value) => top + (maximum - value) * ((height - top - bottom) / (maximum - minimum));
  const points = values.map((value, index) => `${xAt(index).toFixed(2)},${yAt(value).toFixed(2)}`).join(" ");
  const areaPoints = `${side},${height - bottom} ${points} ${width - side},${height - bottom}`;
  const change = detail.price_summary.change_pct;
  const positive = change === null || change >= 0;
  const firstDate = rows[0].date.slice(5).replace("-", "/");
  const lastDate = rows[rows.length - 1].date.slice(5).replace("-", "/");
  const gridLines = [0, 0.5, 1].map((ratio) => {
    const y = top + ratio * (height - top - bottom);
    const value = maximum - ratio * (maximum - minimum);
    return `<line x1="${side}" y1="${y}" x2="${width - side}" y2="${y}"/><text x="${side + 3}" y="${y - 4}">$${formatNumber(value, 2)}</text>`;
  }).join("");
  return `
    ${sourceMarkup}
    <div class="chart-summary">
      <div><span>期間騰落率</span><strong class="${positive ? "positive" : "negative"}">${change === null ? "—" : `${change >= 0 ? "+" : ""}${formatNumber(change, 2)}%`}</strong></div>
      <div><span>高値</span><strong>${formatMoney(detail.price_summary.high)}</strong></div>
      <div><span>安値</span><strong>${formatMoney(detail.price_summary.low)}</strong></div>
    </div>
    <svg class="price-chart ${positive ? "up" : "down"}" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHtml(rows[0].date)}から${escapeHtml(rows[rows.length - 1].date)}までの終値推移">
      <g class="chart-grid">${gridLines}</g>
      <polygon class="chart-area" points="${areaPoints}"/>
      <polyline class="chart-line" points="${points}"/>
      <circle class="chart-point" cx="${xAt(rows.length - 1)}" cy="${yAt(values[values.length - 1])}" r="4"/>
      <text class="chart-date" x="${side}" y="${height - 8}">${escapeHtml(firstDate)}</text>
      <text class="chart-date chart-date-last" x="${width - side}" y="${height - 8}">${escapeHtml(lastDate)}</text>
    </svg>
    <p class="chart-note">外部市場データの終値 ${rows.length.toLocaleString("ja-JP")}営業日分を表示しています。内部DBの価格履歴は使用していません。</p>
  `;
}

function renderDetail(row, detail = null, detailMessage = "評価内訳を読み込み中…") {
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
      <div class="detail-row"><span>評価ランク</span><strong><span class="badge rating-${escapeHtml(row.rating)}">${escapeHtml(row.rating)}</span></strong></div>
    </section>
    <section class="detail-section chart-section">
      <div class="detail-section-heading"><h3>株価推移</h3><span>${detail ? `基準日 ${escapeHtml(detail.as_of)}` : ""}</span></div>
      ${detail ? renderPriceChart(detail) : '<div class="chart-empty">株価データを読み込み中…</div>'}
    </section>
    <section class="detail-section evaluation-section">
      <h3>評価項目と判定理由</h3>
      ${detail ? renderEvaluationItems(detail) : `<div class="detail-inline-state">${escapeHtml(detailMessage)}</div>`}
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

async function loadStockDetail(row) {
  renderDetail(row);
  const query = new URLSearchParams({ days: "90" });
  if (row.market_date) query.set("as_of", row.market_date);
  if (row.score_date) query.set("score_date", row.score_date);
  try {
    const response = await fetch(`/api/stocks/${encodeURIComponent(row.stock_id)}/detail?${query}`, { cache: "no-store" });
    const detail = await response.json();
    if (!response.ok) throw new Error(detail.error || "銘柄詳細を取得できませんでした");
    if (state.selectedId === row.stock_id) renderDetail(row, detail);
  } catch (error) {
    if (state.selectedId === row.stock_id) {
      renderDetail(row, null, "評価内訳を取得できませんでした。");
    }
    showToast(error.message, true);
  }
}

function selectRow(stockId) {
  state.selectedId = stockId;
  const row = state.payload.results.find((item) => item.stock_id === stockId);
  renderTable();
  $("#detail-panel").classList.add("open");
  void loadStockDetail(row);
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
  if (selected) void loadStockDetail(selected);
  else renderDetail(null);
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
    if (state.targetPayload) await loadTargets({ page: 1 });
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
  $$('th button[data-result-sort]').forEach((button) => {
    button.addEventListener("click", () => {
      const key = button.dataset.resultSort;
      state.sort = {
        key,
        direction: state.sort.key === key && state.sort.direction === "desc" ? "asc" : "desc",
      };
      renderTable();
    });
  });
  $("#target-search-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    state.targets.search = $("#target-search").value.trim();
    try {
      await loadTargets({ page: 1 });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $("#target-status-filter").addEventListener("change", async (event) => {
    state.targets.status = event.target.value;
    try {
      await loadTargets({ page: 1 });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $$('[data-target-sort]').forEach((button) => {
    button.addEventListener("click", async () => {
      const key = button.dataset.targetSort;
      state.targets.direction = state.targets.sort === key && state.targets.direction === "asc" ? "desc" : "asc";
      state.targets.sort = key;
      try {
        await loadTargets({ page: 1 });
      } catch (error) {
        showToast(error.message, true);
      }
    });
  });
  $("#target-previous-page").addEventListener("click", async () => {
    try {
      await loadTargets({ page: state.targets.page - 1 });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $("#target-next-page").addEventListener("click", async () => {
    try {
      await loadTargets({ page: state.targets.page + 1 });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $("#signal-search-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    state.signals.search = $("#signal-search").value.trim();
    try {
      await loadSignals({ page: 1 });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $("#signal-source-filter").addEventListener("change", async (event) => {
    state.signals.source = event.target.value;
    try {
      await loadSignals({ page: 1 });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $("#signal-type-filter").addEventListener("change", async (event) => {
    state.signals.signalType = event.target.value;
    try {
      await loadSignals({ page: 1 });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $("#signal-status-filter").addEventListener("change", async (event) => {
    state.signals.status = event.target.value;
    try {
      await loadSignals({ page: 1 });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $$('[data-signal-sort]').forEach((button) => {
    button.addEventListener("click", async () => {
      const key = button.dataset.signalSort;
      state.signals.direction = state.signals.sort === key && state.signals.direction === "desc" ? "asc" : "desc";
      state.signals.sort = key;
      try {
        await loadSignals({ page: 1 });
      } catch (error) {
        showToast(error.message, true);
      }
    });
  });
  $("#signal-previous-page").addEventListener("click", async () => {
    try {
      await loadSignals({ page: state.signals.page - 1 });
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $("#signal-next-page").addEventListener("click", async () => {
    try {
      await loadSignals({ page: state.signals.page + 1 });
    } catch (error) {
      showToast(error.message, true);
    }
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
  window.addEventListener("hashchange", renderRoute);
}

document.addEventListener("DOMContentLoaded", async () => {
  bindControls();
  try {
    await loadDashboard();
    await renderRoute();
  } catch (error) {
    showToast(error.message, true);
    $("#empty-state").hidden = false;
  }
});
