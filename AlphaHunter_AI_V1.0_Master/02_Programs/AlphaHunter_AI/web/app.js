const state = {
  payload: null,
  rating: "ALL",
  risk: 100,
  liquidity: 0,
  search: "",
  sort: { key: "net", direction: "desc" },
  selectedId: null,
  currentRunId: null,
  resultMode: "TOP20",
  newlyAddedRows: null,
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
  newsPayload: null,
  news: {
    evaluation: "ALL",
    search: "",
  },
  etf: {
    market: "US",
    sort: "recommendation",
    direction: "desc",
    payload: null,
    rows: [],
    refreshJobId: null,
    refreshPollTimer: null,
    completedRefreshJobId: null,
  },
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
  refreshJobId: null,
  refreshPollTimer: null,
  completedRefreshJobId: null,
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

function safeExternalUrl(value) {
  try {
    const url = new URL(String(value || ""));
    return ["http:", "https:"].includes(url.protocol) ? url.href : "";
  } catch {
    return "";
  }
}

function japaneseTranslationUrl(value) {
  const sourceUrl = safeExternalUrl(value);
  if (!sourceUrl) return "";
  const translated = new URL("https://translate.google.com/translate");
  translated.searchParams.set("hl", "ja");
  translated.searchParams.set("sl", "auto");
  translated.searchParams.set("tl", "ja");
  translated.searchParams.set("u", sourceUrl);
  return translated.href;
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

function formatPriceChange(amount, percent) {
  if (amount === null || amount === undefined) return "—";
  const percentText = percent === null || percent === undefined
    ? ""
    : ` (${formatPriceChangePercent(percent)})`;
  return `${formatPriceChangeAmount(amount)}${percentText}`;
}

function moomooMarketCode({ market = "", exchange = "", ticker = "" } = {}) {
  const marketText = String(market || "").trim().toUpperCase();
  const exchangeText = String(exchange || "").trim().toUpperCase();
  if (
    marketText === "JP"
    || ["JPX", "TSE", "TYO", "TOKYO"].some((value) => exchangeText.includes(value))
    || (/^\d{4}$/.test(String(ticker || "").trim()) && !marketText && !exchangeText)
  ) {
    return "JP";
  }
  return "US";
}

function moomooInstrumentUrl(ticker, context = {}) {
  const symbol = String(ticker || "").trim().toUpperCase();
  if (!symbol || !/^[A-Z0-9.\-]+$/.test(symbol)) return "";
  const marketCode = moomooMarketCode({ ...context, ticker: symbol });
  return `https://www.moomoo.com/ja/stock/${encodeURIComponent(symbol)}-${marketCode}`;
}

function moomooTickerLink(ticker, context = {}, content = null) {
  const url = moomooInstrumentUrl(ticker, context);
  const label = content ?? `<strong>${escapeHtml(ticker)} ↗</strong>`;
  if (!url) return label;
  return `<a class="moomoo-instrument-link" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" title="Moomooで${escapeHtml(ticker)}の詳細を開く">${label}</a>`;
}

function formatPriceChangeAmount(amount) {
  if (amount === null || amount === undefined) return "—";
  return `${amount > 0 ? "+" : ""}$${formatNumber(amount, 2)}`;
}

function formatPriceChangePercent(percent) {
  if (percent === null || percent === undefined) return "—";
  return `${percent > 0 ? "+" : ""}${formatNumber(percent, 2)}%`;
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
  const sourceRows = state.resultMode === "NEW"
    ? (state.newlyAddedRows || [])
    : state.payload.results;
  const rows = sourceRows.filter((row) => {
    if (state.rating !== "ALL" && row.rating !== state.rating) return false;
    if (row.risk > state.risk) return false;
    if (row.dollar_volume < state.liquidity) return false;
    if (query && !`${row.ticker} ${row.company_name} ${row.industry}`.toUpperCase().includes(query)) return false;
    return true;
  });
  const { key, direction } = state.sort;
  return rows.sort((a, b) => {
    const left = a[key];
    const right = b[key];
    let comparison;
    if (typeof left === "string" || typeof right === "string") {
      comparison = String(left ?? "").localeCompare(String(right ?? ""), "ja");
    } else {
      comparison = Number(left ?? 0) - Number(right ?? 0);
    }
    const primary = direction === "asc" ? comparison : -comparison;
    if (primary !== 0) return primary;
    if (key !== "net") {
      const netComparison = Number(b.net ?? -1) - Number(a.net ?? -1);
      if (netComparison !== 0) return netComparison;
    }
    return String(a.ticker ?? "").localeCompare(String(b.ticker ?? ""), "ja");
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
  const showingNew = state.resultMode === "NEW";
  $("#show-new-results").classList.toggle("active", showingNew);
  $("#show-new-results").setAttribute("aria-pressed", String(showingNew));
  $("#show-top20-results").classList.toggle("active", !showingNew);
  $("#show-top20-results").setAttribute("aria-pressed", String(!showingNew));
  const timestamp = new Date(state.payload.updated_at);
  $("#updated-at").textContent = Number.isNaN(timestamp.getTime())
    ? `${state.payload.updated_at} 更新`
    : `${timestamp.toLocaleString("ja-JP", { hour12: false })} 更新`;
}

function renderThresholds() {
  const thresholds = state.payload.thresholds;
  $("#threshold-max-price").value = thresholds.max_price
    ?? state.payload.configured_thresholds?.max_price
    ?? "";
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
      <td class="ticker-cell">${moomooTickerLink(row.ticker, { exchange: row.exchange })}<small>${escapeHtml(row.company_name)}</small></td>
      <td class="industry-cell" title="${escapeHtml(row.industry)}">${escapeHtml(row.industry)}</td>
      <td class="numeric">${formatMoney(row.price)}</td>
      <td class="numeric ${row.price_change > 0 ? "positive" : row.price_change < 0 ? "negative" : ""}">${formatPriceChangeAmount(row.price_change)}</td>
      <td class="numeric ${row.price_change_pct > 0 ? "positive" : row.price_change_pct < 0 ? "negative" : ""}">${formatPriceChangePercent(row.price_change_pct)}</td>
      <td class="numeric score-alpha">${formatNumber(row.alpha)}</td>
      <td class="numeric score-risk">${formatNumber(row.risk)}</td>
      <td class="numeric score-net">${formatNumber(row.net)}</td>
      <td class="numeric"><div class="move-risk-cell" title="${escapeHtml(`予測対象: ${row.predicted_for_date || "－"} / 方向: ${row.direction_label || "NEUTRAL"} / ${(row.extreme_move_factors || []).join(" / ")}`)}"><span class="badge move-risk-${escapeHtml((row.extreme_move_risk_level || "NORMAL").toLowerCase())}">${row.extreme_move_risk_level === "HIGH" ? "高 " : row.extreme_move_risk_level === "ELEVATED" ? "注意 " : ""}${formatOptionalNumber(row.extreme_move_risk_score)}</span><small>上昇 ${formatOptionalNumber(row.upside_score)}</small></div></td>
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
  $("#ranking-title").textContent = state.resultMode === "NEW"
    ? "新規追加銘柄"
    : "Top20評価ランキング";

  $$('[data-testid="result-row"]').forEach((element) => {
    const select = (event) => {
      if (event.target.closest("a")) return;
      selectRow(Number(element.dataset.stockId));
    };
    element.addEventListener("click", select);
    element.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") select(event);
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
      <td class="ticker-cell">${moomooTickerLink(row.ticker, { exchange: row.exchange })}</td>
      <td class="company-name" title="${escapeHtml(row.company_name)}">${escapeHtml(row.company_name)}</td>
      <td>${escapeHtml(row.exchange)}</td>
      <td class="industry-cell" title="${escapeHtml(row.industry)}">${escapeHtml(row.industry)}</td>
      <td class="numeric">${formatMoney(row.price)}</td>
      <td class="numeric ${row.price_change > 0 ? "positive" : row.price_change < 0 ? "negative" : ""}">${formatPriceChangeAmount(row.price_change)}</td>
      <td class="numeric ${row.price_change_pct > 0 ? "positive" : row.price_change_pct < 0 ? "negative" : ""}">${formatPriceChangePercent(row.price_change_pct)}</td>
      <td class="numeric">${formatVolume(row.dollar_volume)}</td>
      <td class="numeric score-net">${formatOptionalNumber(row.net)}</td>
      <td class="numeric"><div class="move-risk-cell" title="${escapeHtml(`予測対象: ${row.predicted_for_date || "－"} / 方向: ${row.direction_label || "NEUTRAL"} / ${(row.extreme_move_factors || []).join(" / ")}`)}"><span class="badge move-risk-${escapeHtml((row.extreme_move_risk_level || "NORMAL").toLowerCase())}">${row.extreme_move_risk_level === "HIGH" ? "高 " : row.extreme_move_risk_level === "ELEVATED" ? "注意 " : ""}${formatOptionalNumber(row.extreme_move_risk_score)}</span><small>上昇 ${formatOptionalNumber(row.upside_score)}</small></div></td>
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
  const riskTypes = new Set(["DOWNGRADE", "RISK_ALERT", "SCAN_HIGH_RISK", "EXTREME_MOVE_RISK"]);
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

async function loadNewlyAddedRows() {
  const rows = [];
  let page = 1;
  let totalPages = 1;
  do {
    const query = new URLSearchParams({
      page: String(page),
      page_size: "100",
      status: "NEW",
      sort: "added_date",
      direction: "desc",
    });
    const response = await fetch(`/api/scan-targets?${query}`, { cache: "no-store" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "新規追加銘柄を取得できませんでした");
    rows.push(...payload.targets.map((row) => ({
      ...row,
      status: "新規",
      checks: { listed: true, warning_free: true, data_current: true },
      explanation: "今回のスキャンで対象リストへ新規追加された銘柄です。",
    })));
    totalPages = payload.pagination.total_pages;
    page += 1;
  } while (page <= totalPages);
  state.newlyAddedRows = rows;
}

function resetResultFilters() {
  state.rating = "ALL";
  state.risk = 100;
  state.liquidity = 0;
  state.search = "";
  state.sort = { key: "net", direction: "desc" };
  $$(".filter-chip").forEach((chip) => {
    chip.classList.toggle("active", chip.dataset.rating === "ALL");
  });
  $("#risk-filter").value = "100";
  $("#liquidity-filter").value = "0";
  $("#search-filter").value = "";
}

function newsRows() {
  if (!state.newsPayload) return [];
  const query = state.news.search.trim().toUpperCase();
  return state.newsPayload.events.filter((item) => {
    if (state.news.evaluation !== "ALL" && item.evaluation !== state.news.evaluation) return false;
    const searchable = `${item.headline} ${item.summary} ${item.event_type} ${item.tickers.join(" ")} ${item.companies.join(" ")} ${item.industries.join(" ")}`.toUpperCase();
    return !query || searchable.includes(query);
  });
}

function renderNews() {
  if (!state.newsPayload) return;
  const { summary } = state.newsPayload;
  $("#news-summary-total").textContent = summary.total.toLocaleString("ja-JP");
  $("#news-summary-positive").textContent = summary.positive.toLocaleString("ja-JP");
  $("#news-summary-negative").textContent = summary.negative.toLocaleString("ja-JP");
  $("#news-summary-neutral").textContent = summary.neutral.toLocaleString("ja-JP");
  $$(".news-summary-filter").forEach((button) => {
    const active = button.dataset.newsEvaluation === state.news.evaluation;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  const rows = newsRows();
  $("#news-result-count").textContent = `${rows.length.toLocaleString("ja-JP")} 件を表示`;
  $("#news-window-label").textContent = `${formatScanDatetime(state.newsPayload.from)} ～ ${formatScanDatetime(state.newsPayload.to)}`;
  $("#news-list").innerHTML = rows.map((item) => {
    const score = Math.round(Math.abs(Number(item.direction_score || 0)));
    const externalUrl = japaneseTranslationUrl(item.source_url);
    const source = externalUrl
      ? `<a href="${escapeHtml(externalUrl)}" target="_blank" rel="noopener noreferrer" title="日本語翻訳で元記事を開く">${escapeHtml(item.source_name)}（日本語）↗</a>`
      : `<span>${escapeHtml(item.source_name)}</span>`;
    return `
      <article class="news-card ${item.evaluation.toLowerCase()}" data-testid="news-event-card">
        <div class="news-card-accent"></div>
        <div class="news-card-body">
          <div class="news-card-meta">
            <span class="badge news-event-type">${escapeHtml(item.event_type)}</span>
            <time datetime="${escapeHtml(item.published_at)}">${escapeHtml(formatScanDatetime(item.published_at))}</time>
            <span>${source}</span>
          </div>
          <h3>${escapeHtml(item.headline)}</h3>
          <p class="news-summary">${escapeHtml(item.summary || "ニュース見出しを市場イベントとして要約しています。")}</p>
          ${item.evidence_quotes?.length ? `
            <blockquote class="news-evidence">根拠: 「${escapeHtml(item.evidence_quotes[0])}」</blockquote>
            <p class="news-classifier">${item.classification_method === "AI" ? "AI分類" : "ルール分類"} · 信頼度 ${Math.round(Number(item.confidence || 0) * 100)}%${item.review_status === "REVIEW_REQUIRED" ? " · 要確認" : ""}</p>
          ` : ""}
          <div class="news-impact-grid">
            <div><span>市場評価</span><strong class="news-evaluation ${item.evaluation.toLowerCase()}">${escapeHtml(item.evaluation_label)}</strong><small>${escapeHtml(item.evaluation_reason)} · 方向度 ${score}</small></div>
            <div><span>影響する業種</span><strong>${item.industries.map((value) => escapeHtml(value)).join(" / ") || "未分類"}</strong><small>関連銘柄 ${item.tickers.map((value) => escapeHtml(value)).join(", ")}</small></div>
            <div><span>市場影響度</span><strong>${formatNumber(item.impact_score, 0)}</strong><small>100点換算の材料強度</small></div>
          </div>
        </div>
      </article>
    `;
  }).join("");
  $("#news-empty-state").hidden = rows.length > 0;
}

async function loadNews() {
  const response = await fetch("/api/market-news?hours=24", { cache: "no-store" });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "ニュースを取得できませんでした");
  state.newsPayload = payload;
  renderNews();
}

function formatEtfPrice(row) {
  if (row.price === null || row.price === undefined) return "—";
  const digits = row.currency === "USD" ? 2 : 0;
  const formatted = Number(row.price).toLocaleString("ja-JP", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  return row.currency === "USD" ? `約 $${formatted}` : `約 ¥${formatted}`;
}

function compareEtfValues(left, right, key) {
  const a = key === "rank" ? left.recommendation : left[key];
  const b = key === "rank" ? right.recommendation : right[key];
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a ?? "").localeCompare(String(b ?? ""), "ja");
}

function formatEtfLeverage(row) {
  const multiplier = Number(row.leverageMultiplier);
  const hasMultiplier = Number.isFinite(multiplier);
  const multiplierText = hasMultiplier ? `${formatNumber(multiplier, multiplier % 1 ? 1 : 0)}x` : "倍率不明";
  if (row.leverageType === "INVERSE") return `インバース (${multiplierText})`;
  if (row.leverageType === "LEVERAGED") return `あり (${multiplierText})`;
  return "なし (1x)";
}

function updateEtfSortHeaders() {
  $$('[data-etf-sort]').forEach((button) => {
    const active = button.dataset.etfSort === state.etf.sort;
    button.classList.toggle("active-sort", active);
    button.dataset.sortIndicator = active ? (state.etf.direction === "desc" ? "▼" : "▲") : "";
    const heading = button.closest("th");
    if (active) heading.setAttribute("aria-sort", state.etf.direction === "desc" ? "descending" : "ascending");
    else heading.removeAttribute("aria-sort");
  });
}

function renderEtfRanking() {
  const direction = state.etf.direction === "desc" ? -1 : 1;
  const rows = state.etf.rows
    .filter((row) => row.market === state.etf.market)
    .sort((a, b) => {
      const primary = compareEtfValues(a, b, state.etf.sort) * direction;
      return primary || b.recommendation - a.recommendation;
    });
  $("#etf-body").innerHTML = rows.map((row, index) => {
    const riskClass = row.risk === "高" ? "high" : row.risk === "低" ? "low" : "medium";
    return `
      <tr data-etf-ticker="${escapeHtml(row.ticker)}">
        <td class="rank">${index + 1}</td>
        <td class="etf-product">${moomooTickerLink(
          row.ticker,
          { market: row.market },
          `<strong>${escapeHtml(row.name)}</strong><small>${escapeHtml(row.ticker)} ↗</small>`,
        )}</td>
        <td>${escapeHtml(row.type)}</td>
        <td><span class="etf-leverage ${escapeHtml(row.leverageType.toLowerCase())}">${escapeHtml(formatEtfLeverage(row))}</span></td>
        <td class="numeric">${escapeHtml(formatEtfPrice(row))}</td>
        <td class="numeric">${escapeHtml(row.historyReturn)}</td>
        <td><span class="badge etf-risk ${riskClass}">${escapeHtml(row.risk)}</span></td>
        <td class="numeric"><span class="etf-score">${formatNumber(row.recommendation, 0)}</span></td>
        <td class="etf-reason">${escapeHtml(row.reason)}</td>
      </tr>
    `;
  }).join("");
  const isUs = state.etf.market === "US";
  $("#etf-market-eyebrow").textContent = isUs ? "UNITED STATES" : "JAPAN";
  $("#etf-market-title").textContent = isUs ? "米国ETF 推奨ランキング" : "日本ETF 推奨ランキング";
  $("#etf-result-count").textContent = `${rows.length} 商品`;
  $("#etf-range-label").textContent = `${rows.length} 商品`;
  $("#etf-updated-at").textContent = state.etf.payload?.updated_at
    ? `更新 ${formatScanDatetime(state.etf.payload.updated_at)}`
    : "未更新（参考値）";
  $$(".etf-market-filter").forEach((button) => {
    const active = button.dataset.etfMarket === state.etf.market;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  updateEtfSortHeaders();
}

async function loadEtfRankings() {
  const response = await fetch("/api/etf-rankings", { cache: "no-store" });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "ETFランキングを取得できませんでした");
  state.etf.payload = payload;
  state.etf.rows = (payload.rows || []).map((row) => ({
    market: row.market,
    ticker: row.ticker,
    name: row.name,
    type: row.category,
    leverageMultiplier: row.leverage_multiplier === null || row.leverage_multiplier === undefined
      ? null
      : Number(row.leverage_multiplier),
    leverageType: row.leverage_type || "STANDARD",
    leverageSort: row.leverage_type === "STANDARD"
      ? 1
      : Math.abs(Number(row.leverage_multiplier ?? 1)) + 10,
    price: row.price,
    currency: row.currency,
    historyReturn: row.long_term_return === null || row.long_term_return === undefined
      ? "—"
      : `年率 ${formatNumber(Number(row.long_term_return) * 100, 1)}%`,
    historyReturnSort: Number(row.long_term_return ?? -999),
    risk: row.risk_label || "—",
    riskSort: Number(row.risk_score ?? -1),
    recommendation: Number(row.recommendation_score ?? 0),
    reason: row.recommendation_reason || "再スキャン後に計算されます。",
  }));
  renderEtfRanking();
}

async function renderRoute() {
  const requested = window.location.hash.slice(1);
  const view = ["targets", "etf", "signals", "news"].includes(requested) ? requested : "results";
  const isTargets = view === "targets";
  const isEtf = view === "etf";
  const isSignals = view === "signals";
  const isNews = view === "news";
  const isResults = view === "results";
  $("#results").hidden = !isResults;
  $("#targets").hidden = !isTargets;
  $("#etf").hidden = !isEtf;
  $("#signals").hidden = !isSignals;
  $("#news").hidden = !isNews;
  const pageNames = { results: "Top20", targets: "スキャン対象", etf: "ETF", signals: "シグナル", news: "ニュース" };
  const eyebrows = { results: "TOP 20 MARKET SCAN", targets: "SCAN UNIVERSE", etf: "ETF RECOMMENDATION", signals: "SIGNAL MONITOR", news: "24-HOUR MARKET INTELLIGENCE" };
  $("#page-title").textContent = pageNames[view];
  $("#page-eyebrow").textContent = eyebrows[view];
  document.title = `${pageNames[view]} | AlphaHunter AI`;
  $(".results-only").hidden = !isResults;
  $("#refresh-button").hidden = isEtf;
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
  if (isEtf && !state.etf.payload) {
    try {
      await loadEtfRankings();
    } catch (error) {
      showToast(error.message, true);
    }
  } else if (isEtf) {
    renderEtfRanking();
  }
  if (isSignals && !state.signalPayload) {
    try {
      await loadSignals({ page: 1 });
    } catch (error) {
      showToast(error.message, true);
      $("#signals-empty-state").hidden = false;
    }
  }
  if (isNews && !state.newsPayload) {
    try {
      await loadNews();
    } catch (error) {
      showToast(error.message, true);
      $("#news-empty-state").hidden = false;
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
  const sourceRows = state.resultMode === "NEW"
    ? (state.newlyAddedRows || [])
    : state.payload.results;
  const row = sourceRows.find((item) => item.stock_id === stockId);
  if (!row) return;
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
  state.resultMode = "TOP20";
  state.newlyAddedRows = null;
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

const scanStatusLabels = {
  WAITING: "実施待ち",
  RUNNING: "実施中",
  AWAITING_ACTION: "判断待ち",
  COMPLETED: "完了",
  PARTIAL: "一部失敗",
  FAILED: "失敗",
  SKIPPED: "未実施",
  CANCELLED: "中止",
};

function renderScanProgress(job) {
  const overlay = $("#scan-progress-overlay");
  overlay.hidden = false;
  const terminalCount = job.stages.filter((stage) =>
    ["COMPLETED", "PARTIAL", "FAILED", "SKIPPED", "CANCELLED"].includes(stage.status)
  ).length;
  $("#scan-progress-count").textContent = `${terminalCount} / ${job.stages.length}`;
  $("#scan-progress-bar-value").style.width = `${job.stages.length ? terminalCount / job.stages.length * 100 : 0}%`;
  $("#scan-progress-message").textContent = job.message || "状態を確認しています";
  const overall = $("#scan-progress-overall");
  overall.textContent = scanStatusLabels[job.status] || job.status;
  overall.className = `scan-overall-status status-${job.status.toLowerCase()}`;
  const actions = $("#scan-progress-actions");
  actions.hidden = job.status !== "AWAITING_ACTION";
  if (!actions.hidden) {
    const freshness = job.metadata?.freshness;
    $("#scan-freshness-message").textContent = freshness?.latest_market_date
      ? `保存データ基準日: ${freshness.latest_market_date}（${freshness.business_days_old}営業日前）`
      : "利用できる保存済み市場データがありません";
    actions.querySelector('[data-refresh-action="stored"]').disabled = !freshness?.usable;
  }
  $("#scan-progress-list").innerHTML = job.stages.map((stage, index) => `
    <li class="scan-progress-item status-${stage.status.toLowerCase()}" data-stage-id="${escapeHtml(stage.id)}">
      <span class="scan-progress-dot">${stage.status === "COMPLETED" ? "✓" : stage.status === "FAILED" ? "!" : index + 1}</span>
      <div class="scan-progress-copy">
        <strong>${escapeHtml(stage.label)}</strong>
        <small>${escapeHtml(stage.message || stage.description)}</small>
      </div>
      <span class="scan-progress-state">${escapeHtml(scanStatusLabels[stage.status] || stage.status)}</span>
    </li>
  `).join("");
  const isTerminal = ["COMPLETED", "PARTIAL", "FAILED", "CANCELLED"].includes(job.status);
  $("#scan-progress-stop").hidden = job.status !== "RUNNING";
  $("#scan-progress-close").hidden = !isTerminal;
}

function setRefreshButtonRunning(running) {
  const button = $("#refresh-button");
  button.disabled = running;
  button.classList.toggle("loading", running);
}

async function finishRefreshJob(job) {
  setRefreshButtonRunning(false);
  if (["COMPLETED", "PARTIAL"].includes(job.status) && job.result && state.completedRefreshJobId !== job.job_id) {
    state.completedRefreshJobId = job.job_id;
    await loadDashboard({ runId: job.result.run_id, preserveSelection: true });
    if (state.targetPayload) await loadTargets({ page: 1 });
    const news = job.result.news_sync;
    const activeSources = (news?.sources || [])
      .filter((source) => source.status === "SUCCESS")
      .map((source) => source.name)
      .join("+");
    const newsStatus = news
      ? ` / ニュース ${news.completed}/${news.requested}銘柄・${news.saved}件${activeSources ? ` (${activeSources})` : ""}`
      : "";
    showToast(`更新完了：追加 ${job.result.added.length} / 除外 ${job.result.removed.length}${newsStatus}`);
  } else if (["FAILED", "CANCELLED"].includes(job.status)) {
    showToast(job.message || "再スキャンに失敗しました", true);
  }
}

async function pollRefreshJob(jobId) {
  if (state.refreshJobId !== jobId) return;
  try {
    const response = await fetch(`/api/scan-targets/refresh-status?job_id=${encodeURIComponent(jobId)}`, { cache: "no-store" });
    const job = await response.json();
    if (!response.ok) throw new Error(job.error || "再スキャン状態を取得できませんでした");
    renderScanProgress(job);
    if (job.status === "AWAITING_ACTION") {
      state.refreshPollTimer = null;
      return;
    }
    if (["COMPLETED", "PARTIAL", "FAILED", "CANCELLED"].includes(job.status)) {
      state.refreshPollTimer = null;
      await finishRefreshJob(job);
      return;
    }
  } catch (error) {
    $("#scan-progress-message").textContent = `${error.message}。再確認します。`;
  }
  state.refreshPollTimer = window.setTimeout(() => void pollRefreshJob(jobId), 1000);
}

async function submitRefreshAction(action) {
  if (!state.refreshJobId) return;
  document.querySelectorAll("[data-refresh-action]").forEach((button) => { button.disabled = true; });
  $("#scan-progress-stop").disabled = true;
  try {
    const response = await fetch("/api/scan-targets/refresh-action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_id: state.refreshJobId, action }),
    });
    const job = await response.json();
    if (!response.ok) throw new Error(job.error || "処理を再開できませんでした");
    renderScanProgress(job);
    if (job.status === "RUNNING") void pollRefreshJob(job.job_id);
    else await finishRefreshJob(job);
  } catch (error) {
    showToast(error.message, true);
  } finally {
    document.querySelectorAll("[data-refresh-action]").forEach((button) => { button.disabled = false; });
    $("#scan-progress-stop").disabled = false;
  }
}

async function refreshTargets() {
  setRefreshButtonRunning(true);
  try {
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
    const job = await response.json();
    if (!response.ok) throw new Error(job.error || "対象リストを更新できませんでした");
    state.refreshJobId = job.job_id;
    renderScanProgress(job);
    void pollRefreshJob(job.job_id);
  } catch (error) {
    setRefreshButtonRunning(false);
    showToast(error.message, true);
  }
}

async function restoreActiveRefresh() {
  try {
    const response = await fetch("/api/scan-targets/refresh-status", { cache: "no-store" });
    if (!response.ok) return;
    const job = await response.json();
    if (!["RUNNING", "AWAITING_ACTION"].includes(job.status)) return;
    state.refreshJobId = job.job_id;
    setRefreshButtonRunning(true);
    renderScanProgress(job);
    if (job.status === "RUNNING") void pollRefreshJob(job.job_id);
  } catch {
    // The dashboard remains usable when no in-memory refresh job exists.
  }
}

function setEtfRefreshButtonRunning(running) {
  const button = $("#etf-refresh-button");
  button.disabled = running;
  button.classList.toggle("loading", running);
}

async function finishEtfRefreshJob(job) {
  setEtfRefreshButtonRunning(false);
  if (["COMPLETED", "PARTIAL"].includes(job.status) && job.result && state.etf.completedRefreshJobId !== job.job_id) {
    state.etf.completedRefreshJobId = job.job_id;
    await loadEtfRankings();
    showToast(`ETF更新完了：${job.result.updated}/${job.result.total}商品`);
  } else if (job.status === "FAILED") {
    showToast(job.message || "ETF再スキャンに失敗しました", true);
  }
}

async function pollEtfRefreshJob(jobId) {
  if (state.etf.refreshJobId !== jobId) return;
  try {
    const response = await fetch(`/api/etf-rankings/refresh-status?job_id=${encodeURIComponent(jobId)}`, { cache: "no-store" });
    const job = await response.json();
    if (!response.ok) throw new Error(job.error || "ETF再スキャン状態を取得できませんでした");
    renderScanProgress(job);
    if (["COMPLETED", "PARTIAL", "FAILED"].includes(job.status)) {
      state.etf.refreshPollTimer = null;
      await finishEtfRefreshJob(job);
      return;
    }
  } catch (error) {
    $("#scan-progress-message").textContent = `${error.message}。再確認します。`;
  }
  state.etf.refreshPollTimer = window.setTimeout(() => void pollEtfRefreshJob(jobId), 1000);
}

async function refreshEtfs() {
  setEtfRefreshButtonRunning(true);
  try {
    const response = await fetch("/api/etf-rankings/refresh", { method: "POST" });
    const job = await response.json();
    if (!response.ok) throw new Error(job.error || "ETF再スキャンを開始できませんでした");
    state.etf.refreshJobId = job.job_id;
    renderScanProgress(job);
    void pollEtfRefreshJob(job.job_id);
  } catch (error) {
    setEtfRefreshButtonRunning(false);
    showToast(error.message, true);
  }
}

async function restoreActiveEtfRefresh() {
  try {
    const response = await fetch("/api/etf-rankings/refresh-status", { cache: "no-store" });
    if (!response.ok) return;
    const job = await response.json();
    if (job.status !== "RUNNING") return;
    state.etf.refreshJobId = job.job_id;
    setEtfRefreshButtonRunning(true);
    renderScanProgress(job);
    void pollEtfRefreshJob(job.job_id);
  } catch {
    // ETF ranking remains readable when no in-memory refresh job exists.
  }
}

function bindControls() {
  $("#etf-refresh-button").addEventListener("click", refreshEtfs);
  $$(".etf-market-filter").forEach((button) => {
    button.addEventListener("click", () => {
      state.etf.market = button.dataset.etfMarket;
      state.etf.sort = "recommendation";
      state.etf.direction = "desc";
      renderEtfRanking();
    });
  });
  $$('[data-etf-sort]').forEach((button) => {
    button.addEventListener("click", () => {
      const key = button.dataset.etfSort;
      state.etf.direction = state.etf.sort === key
        ? (state.etf.direction === "desc" ? "asc" : "desc")
        : (key === "name" || key === "type" || key === "reason" ? "asc" : "desc");
      state.etf.sort = key;
      renderEtfRanking();
    });
  });
  $("#show-new-results").addEventListener("click", async () => {
    const button = $("#show-new-results");
    button.disabled = true;
    try {
      if (!state.newlyAddedRows) await loadNewlyAddedRows();
      state.resultMode = "NEW";
      resetResultFilters();
      state.selectedId = state.newlyAddedRows[0]?.stock_id ?? null;
      renderSummary();
      renderTable();
      if (state.newlyAddedRows[0]) void loadStockDetail(state.newlyAddedRows[0]);
      else renderDetail(null);
    } catch (error) {
      showToast(error.message, true);
    } finally {
      button.disabled = false;
    }
  });
  $("#show-top20-results").addEventListener("click", () => {
    state.resultMode = "TOP20";
    resetResultFilters();
    state.selectedId = state.payload.results[0]?.stock_id ?? null;
    renderSummary();
    renderTable();
    if (state.payload.results[0]) void loadStockDetail(state.payload.results[0]);
    else renderDetail(null);
  });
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
      state.targets.direction = state.targets.sort === key
        ? (state.targets.direction === "desc" ? "asc" : "desc")
        : "desc";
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
  $("#news-evaluation-filter").addEventListener("change", (event) => {
    state.news.evaluation = event.target.value;
    renderNews();
  });
  $$(".news-summary-filter").forEach((button) => {
    button.addEventListener("click", () => {
      state.news.evaluation = button.dataset.newsEvaluation;
      $("#news-evaluation-filter").value = state.news.evaluation;
      renderNews();
    });
  });
  $("#news-search").addEventListener("input", (event) => {
    state.news.search = event.target.value;
    renderNews();
  });
  $("#news-reload").addEventListener("click", async () => {
    try {
      await loadNews();
      showToast("直近24時間のニュースを再読み込みしました");
    } catch (error) {
      showToast(error.message, true);
    }
  });
  $("#refresh-button").addEventListener("click", refreshTargets);
  $("#scan-progress-stop").addEventListener("click", () => void submitRefreshAction("cancel"));
  document.querySelectorAll("[data-refresh-action]").forEach((button) => {
    button.addEventListener("click", () => void submitRefreshAction(button.dataset.refreshAction));
  });
  $("#scan-progress-close").addEventListener("click", () => {
    $("#scan-progress-overlay").hidden = true;
  });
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
  void restoreActiveRefresh();
  void restoreActiveEtfRefresh();
  try {
    await loadDashboard();
    await renderRoute();
  } catch (error) {
    showToast(error.message, true);
    $("#empty-state").hidden = false;
  }
});
