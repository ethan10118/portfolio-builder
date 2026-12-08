/* AI-assisted Portfolio Builder UI. Financial calculations live in Python. */
"use strict";

(() => {
  const $ = (id) => document.getElementById(id);
  const COLORS = ["#7ee0c2", "#619ad0", "#c7b17b", "#ad94d1", "#5cb8cd", "#e39791", "#9ab78d", "#9db0cd", "#d5a56b", "#86b6bc", "#ae9cac", "#c0b993"];
  const assetColor = (index) => COLORS[index] || `hsl(${(index * 137.508) % 360} 47% 67%)`;
  const state = { bootstrap: null, tabs: [], active: null, csrf: "", chartView: "density", chartScale: "log", chartRange: "focus", chartRevision: 0, searchToken: 0, searchIndex: -1, searchTimer: null, searchController: null, toastTimer: null, rateHistory: null, rateHistoryYears: null, rateHistoryLoading: false, yieldKind: "nominal", visibleRateSeries: null };
  const numberFormatter = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
  const moneyFormatter = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
  const clone = (value) => JSON.parse(JSON.stringify(value));
  const finite = (value) => typeof value === "number" && Number.isFinite(value);
  const money = (value) => finite(value) ? moneyFormatter.format(value) : "—";
  const percent = (value, digits = 1) => finite(value) ? `${(value * 100).toFixed(digits)}%` : "—";
  const numeric = (value, digits = 2) => finite(value) ? value.toFixed(digits) : "—";
  const fingerprint = (config) => JSON.stringify(config);
  const activeTab = () => state.tabs.find((tab) => tab.id === state.active);
  const newId = () => `draft-${globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`}`;
  const plotText = (value) => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
  const blockLabel = (months) => window.PortfolioPresets.validBlockLength(months) ? `${months}-month blocks` : "block length unavailable";

  function el(tag, className = "", text = null) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== null) element.textContent = String(text);
    return element;
  }

  function dateLabel(value) {
    if (!value) return "Not supplied";
    const date = new Date(String(value).slice(0, 10) + "T12:00:00Z");
    return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
  }

  function toast(message, error = false) {
    clearTimeout(state.toastTimer);
    $("toast").textContent = message;
    $("toast").classList.toggle("error", error);
    $("toast").hidden = false;
    state.toastTimer = setTimeout(() => { $("toast").hidden = true; }, error ? 7000 : 4200);
  }

  async function api(path, options = {}) {
    const response = await fetch(path, {
      credentials: "same-origin",
      ...options,
      headers: { "Content-Type": "application/json", "X-CSRF-Token": state.csrf, ...options.headers },
    });
    let payload;
    try { payload = await response.json(); } catch (_) { throw new Error("The server could not complete the request. Please try again in a moment."); }
    if (!response.ok) {
      const delay = Number(response.headers.get("Retry-After"));
      const retry = response.status === 429 && Number.isFinite(delay) && delay > 0
        ? ` Try again in about ${Math.ceil(delay)} seconds.` : "";
      throw new Error((payload.error || `Request failed (${response.status}).`) + retry);
    }
    return payload;
  }

  let chartLibraryPromise = null;
  function loadChartLibrary() {
    if (window.Plotly) return Promise.resolve();
    if (!chartLibraryPromise) {
      chartLibraryPromise = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = `/vendor/plotly.min.js?v=${encodeURIComponent(state.bootstrap?.version || "1.5.1")}`;
        script.async = true;
        let timer;
        const fail = () => {
          clearTimeout(timer);
          script.remove();
          reject(new Error("The chart library could not load. Check your connection, then run the analysis again."));
        };
        script.onload = () => { clearTimeout(timer); window.Plotly ? resolve() : fail(); };
        script.onerror = fail;
        timer = setTimeout(fail, 30000);
        document.head.append(script);
      }).catch((error) => { chartLibraryPromise = null; throw error; });
    }
    return chartLibraryPromise;
  }

  function makeTab(config, id = null, saved = false) {
    const clean = clone(config);
    clean.duration_inputs ||= [];
    return { id: id || newId(), saved, config: clean, savedSnapshot: saved ? fingerprint(clean) : null, dirty: false, result: null, resultSnapshot: null, running: false, request: 0, error: null, names: {}, needsRun: false, visibleAssets: null, correlationAssets: null, tableView: "selected", tableFilter: "", tableSort: "weight", tableDirection: "desc", holdingsExpanded: clean.positions.length <= 10, migrationNote: null, presetId: null };
  }

  function markDirty(tab = activeTab()) {
    if (!tab) return;
    tab.dirty = fingerprint(tab.config) !== tab.savedSnapshot;
    tab.error = null;
    if (tab.result && fingerprint(tab.config) !== tab.resultSnapshot) {
      tab.result = null;
      tab.resultSnapshot = null;
      tab.visibleAssets = null;
      tab.correlationAssets = null;
    }
    tab.needsRun = !tab.result;
    renderTabs();
    renderStatus();
    renderPositionSummary();
    if (activeTab() === tab && !tab.result) clearAnalysisViews();
  }

  function isStale(tab) {
    return Boolean(tab.result && fingerprint(tab.config) !== tab.resultSnapshot);
  }

  function renderTabs() {
    const container = $("portfolio-tabs");
    container.replaceChildren();
    state.tabs.forEach((tab) => {
      const selected = tab.id === state.active;
      const item = el("div", `portfolio-tab${selected ? " active" : ""}`);
      const select = el("button", "tab-select");
      select.type = "button";
      select.id = `tab-${tab.id}`;
      select.setAttribute("role", "tab");
      select.setAttribute("aria-selected", String(selected));
      select.setAttribute("aria-controls", "main-content");
      select.tabIndex = selected ? 0 : -1;
      select.title = tab.config.name;
      if (tab.dirty) {
        const unsaved = el("span", "tab-unsaved");
        unsaved.title = "Unsaved changes";
        select.append(unsaved);
      }
      select.append(el("span", "tab-name", tab.config.name || "Untitled portfolio"));
      select.addEventListener("click", () => switchTab(tab.id));
      select.addEventListener("keydown", (event) => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const index = state.tabs.indexOf(tab);
        const next = event.key === "Home" ? 0 : event.key === "End" ? state.tabs.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + state.tabs.length) % state.tabs.length;
        switchTab(state.tabs[next].id);
        document.getElementById(`tab-${state.active}`)?.focus();
      });
      const close = el("button", "tab-close", "×");
      close.type = "button";
      close.title = `Close ${tab.config.name}`;
      close.setAttribute("aria-label", `Close ${tab.config.name}`);
      close.addEventListener("click", () => closeTab(tab.id));
      item.append(select, close);
      container.append(item);
    });
  }

  function rememberActive() {
    try { localStorage.setItem("portfolio-builder-active", state.active); } catch (_) { /* Persistence remains available through SQLite. */ }
  }

  function switchTab(id) {
    state.active = id;
    rememberActive();
    hideSearch();
    renderTabs();
    renderForm();
    renderResults();
  }

  function createPortfolio() {
    const config = clone(state.bootstrap.default_config);
    config.name = `Portfolio ${state.tabs.length + 1}`;
    config.positions = [];
    config.duration_inputs = [];
    const previousMode = activeTab()?.config.data_mode;
    config.data_mode = state.bootstrap.data_modes.some((mode) => mode.id === previousMode)
      ? previousMode : state.bootstrap.default_config.data_mode;
    config.end_month = null;
    const tab = makeTab(config);
    state.tabs.push(tab);
    switchTab(tab.id);
    $("asset-search").focus();
  }

  async function closeTab(id) {
    const tab = state.tabs.find((item) => item.id === id);
    if (!tab) return;
    if (tab.running || tab.saving) { toast("Wait for this portfolio’s analysis or save to finish before closing it."); return; }
    const message = tab.saved
      ? `Close “${tab.config.name}” and remove its saved copy?${tab.dirty ? " Unsaved changes will also be discarded." : ""}`
      : `Close “${tab.config.name}”${tab.dirty ? " and discard its unsaved changes" : ""}?`;
    if (!window.confirm(message)) return;
    try {
      if (tab.saved) await api(`/api/portfolios/${encodeURIComponent(tab.id)}`, { method: "DELETE" });
      const index = state.tabs.indexOf(tab);
      state.tabs.splice(index, 1);
      if (!state.tabs.length) state.tabs.push(makeTab(state.bootstrap.default_config));
      if (state.active === id) switchTab(state.tabs[Math.min(index, state.tabs.length - 1)].id);
      else renderTabs();
      toast("Portfolio closed.");
    } catch (error) { toast(error.message, true); }
  }

  function renderForm() {
    const tab = activeTab();
    if (!tab) return;
    const config = tab.config;
    $("data-mode").querySelectorAll("[data-unavailable]").forEach((option) => option.remove());
    if (!state.bootstrap.data_modes.some((mode) => mode.id === config.data_mode)) {
      const option = el("option", "", `${config.data_mode} (unavailable on this installation)`);
      option.value = config.data_mode;
      option.disabled = true;
      option.dataset.unavailable = "true";
      $("data-mode").append(option);
    }
    const fields = {
      "data-mode": config.data_mode, "initial-capital": config.initial_capital,
      "contribution-amount": config.contribution_amount, "contribution-frequency": config.contribution_frequency,
      "lookback-years": config.lookback_years, "horizon-years": config.horizon_years,
      "rebalance": config.rebalance, "simulation-paths": config.paths, "block-months": config.block_months,
      "random-seed": config.seed, "end-month": config.end_month || "",
      "risk-free-rate": config.risk_free_rate === null || config.risk_free_rate === undefined ? "" : Number((config.risk_free_rate * 100).toFixed(8)),
    };
    Object.entries(fields).forEach(([id, value]) => { $(id).value = value ?? ""; });
    $("asset-search").value = "";
    $("search-status").textContent = "";
    syncChoiceTiles();
    $("holdings-editor").open = tab.holdingsExpanded;
    renderPositions();
    renderDurationInputs();
    renderSource();
    renderStatus();
  }

  function renderSource() {
    const tab = activeTab();
    const mode = tab.config.data_mode;
    const label = state.bootstrap.data_modes.find((item) => item.id === mode)?.label || mode;
    $("global-source").textContent = mode === "demo" ? "SYNTHETIC DEMO" : label.toUpperCase();
    $("global-source").classList.toggle("demo", mode === "demo");
    $("source-banner").hidden = tab.result ? !tab.result.synthetic : mode !== "demo";
    const notes = {
      demo: `Generated fixtures through ${state.bootstrap.demo_end_month || "the bundled end month"}. They are not market history.`,
      live: "Yahoo Finance adjusted history. Availability and coverage are checked on each run.",
      csv: "Reads your configured local CSV directory. Every asset needs complete adjusted-price history.",
    };
    const available = state.bootstrap.data_modes.some((item) => item.id === mode);
    $("source-note").textContent = available ? notes[mode] || ""
      : "This saved portfolio's data source is unavailable here. Your settings are preserved; select an available source before running.";
    $("synthetic-notice").textContent = "These prices and fund holdings are generated fixtures, not real historical market data."
      + (state.bootstrap.data_modes.some((item) => item.id !== "demo") ? " Select an available market-data source for historical market results." : " This installation provides a demonstration of the portfolio tools.");
    const automatic = state.bootstrap.fred_enabled !== false && mode !== "demo";
    $("risk-free-rate").placeholder = automatic ? "Blank: historical Treasury proxy" : "Enter an annual rate for Sharpe";
    $("risk-free-note").textContent = automatic
      ? "Leave blank for the historical 3-month Treasury yield-derived cash proxy. Enter a rate to use a constant effective annual assumption instead. If the proxy is unavailable, Sharpe is omitted."
      : mode === "demo"
        ? "Synthetic data has no historical Treasury benchmark. Enter an annual rate to illustrate Sharpe under that assumption, or leave blank to omit it."
        : "Automatic Treasury data is unavailable on this installation. Enter an annual rate for a constant-assumption Sharpe ratio, or leave blank to omit it.";
  }

  function renderStatus() {
    const tab = activeTab();
    if (!tab) return;
    $("portfolio-name").textContent = tab.config.name || "Untitled portfolio";
    $("workspace-kicker").textContent = `PORTFOLIO ${String(state.tabs.indexOf(tab) + 1).padStart(2, "0")} / USD`;
    $("result-status").className = "result-status";
    if (tab.running) {
      $("result-status").textContent = "Calculating";
      $("result-status").classList.add("working");
    } else if (tab.error && tab.result) {
      $("result-status").textContent = "Previous result · last run failed";
      $("result-status").classList.add("stale");
    } else if (tab.needsRun || isStale(tab)) {
      $("result-status").textContent = "Results need updating";
      $("result-status").classList.add("stale");
    } else if (tab.result) {
      $("result-status").textContent = "Results up to date";
      $("result-status").classList.add("current");
    } else $("result-status").textContent = "Ready to build";
    const analysisBusy = state.tabs.some((item) => item.running);
    $("run-analysis").disabled = analysisBusy || !state.bootstrap.data_modes.some((mode) => mode.id === tab.config.data_mode);
    $("run-analysis").classList.toggle("running", tab.running);
    $("run-analysis").lastElementChild.textContent = tab.running ? "Running analysis…" : analysisBusy ? "Another portfolio is running…" : "Run analysis";
    $("run-settings-note").textContent = tab.running
      ? `Current selection: ${blockLabel(tab.config.block_months)}. Edits during a run need another run.`
      : tab.result ? `Displayed run: ${blockLabel(tab.result.projection.model?.block_months)}.`
      : `Selected: ${blockLabel(tab.config.block_months)}. Click Run analysis to apply your settings.`;
    $("save-portfolio").disabled = Boolean(tab.saving);
    $("save-portfolio").textContent = tab.saving ? "Saving…" : "Save portfolio";
    $("save-status").textContent = tab.dirty ? "Unsaved changes" : tab.saved ? "Saved for this browser. Clearing cookies loses access." : "Save to restore this portfolio in this browser";
    $("stale-banner").hidden = !tab.needsRun || tab.running;
    $("migration-banner").hidden = !tab.migrationNote;
    $("migration-banner").textContent = tab.migrationNote || "";
    $("error-banner").hidden = !tab.error;
    $("error-banner").textContent = tab.error || "";
    $("export-results").disabled = !tab.result || tab.running;
    $("export-json").disabled = !tab.result || tab.running;
    renderQuickPresets();
  }

  function renderQuickPresets() {
    const tab = activeTab();
    if (!tab || !state.bootstrap) return;
    const mode = tab.config.data_mode;
    const presets = state.bootstrap.examples_by_mode?.[mode] || [];
    const running = state.tabs.find((item) => item.running);
    const sourceAvailable = state.bootstrap.data_modes.some((item) => item.id === mode);
    const unavailable = !sourceAvailable ? "Data source unavailable"
      : mode === "demo" ? "Requires market-data source" : "Assets not in CSV dataset";
    document.querySelectorAll("[data-quick-preset]").forEach((button) => {
      const preset = presets.find((item) => item.id === button.dataset.quickPreset);
      const config = preset ? window.PortfolioPresets.withSelectedBlock(preset.config, tab.config.block_months) : null;
      const selected = Boolean(preset && tab.presetId === preset.id && fingerprint(config) === fingerprint(tab.config));
      const busy = selected && tab.running;
      button.disabled = !preset || Boolean(running) || Boolean(tab.saving);
      button.classList.toggle("active", selected);
      button.classList.toggle("running", busy);
      button.setAttribute("aria-pressed", String(selected));
      button.setAttribute("aria-busy", String(busy));
      button.querySelector(".quick-preset-detail").textContent = busy ? "Loading analysis…" : preset?.description || unavailable;
      button.title = preset ? `Run ${preset.name} with ${blockLabel(config.block_months)} and its other example settings` : unavailable;
    });
    const blockNote = window.PortfolioPresets.validBlockLength(tab.config.block_months)
      ? `Your selected ${blockLabel(tab.config.block_months)} are kept; other example settings are loaded.`
      : "Example settings are loaded, including the default block length.";
    $("quick-preset-note").textContent = running
      ? `Loading data and calculating “${running.config.name}”. You can keep editing; run again if you change its settings.`
      : tab.saving ? "Finishing the current save…"
      : mode === "demo" ? `Run an example with synthetic data. ${blockNote} Diversified needs assets outside this demo. Edited portfolios stay in their own tabs.`
      : mode === "csv" ? `Run an example from your CSV dataset. ${blockNote} Tiles need every constituent. Edited portfolios stay in their own tabs.`
      : `One click runs the full example analysis. ${blockNote} Edited portfolios stay in their own tabs.`;
  }

  async function runQuickPreset(id) {
    const current = activeTab();
    if (!current || current.saving || state.tabs.some((tab) => tab.running)) return;
    const preset = state.bootstrap.examples_by_mode?.[current.config.data_mode]?.find((item) => item.id === id);
    if (!preset) return;
    const config = window.PortfolioPresets.withSelectedBlock(preset.config, current.config.block_months);
    // Preserve saved portfolios, edited drafts and previous results. An untouched
    // starter or unchanged quick-run tab can be reused without losing any work.
    const samePreset = current.presetId === id && fingerprint(config) === fingerprint(current.config);
    const preserve = current.saved || (!samePreset && (current.dirty || current.result || current.needsRun));
    const tab = makeTab(config, preserve ? null : current.id);
    tab.presetId = id;
    if (preserve) state.tabs.push(tab);
    else state.tabs[state.tabs.indexOf(current)] = tab;
    switchTab(tab.id);
    markDirty(tab);
    await runAnalysis();
  }

  function renderPositions() {
    const tab = activeTab();
    const container = $("positions");
    container.replaceChildren();
    if (!tab.config.positions.length) container.append(el("p", "field-note", "Search for a company or ticker, or choose a quick-run tile."));
    tab.config.positions.forEach((position, index) => {
      const row = el("div", "position-row");
      row.dataset.symbol = position.symbol;
      const identity = el("div", "position-identity");
      const swatch = el("span", "asset-swatch");
      swatch.style.background = assetColor(index);
      const text = el("div");
      text.append(el("div", "position-symbol", position.symbol));
      const amount = el("div", "position-value");
      // Symbols remain stable when an earlier row is removed.
      amount.dataset.positionSymbol = position.symbol;
      text.append(amount);
      identity.append(swatch, text);
      identity.title = tab.names[position.symbol] || position.symbol;
      const weight = el("div", "position-weight");
      const input = el("input");
      input.type = "number";
      input.min = "0.01";
      input.max = "100";
      input.step = "0.01";
      input.required = true;
      input.value = finite(position.weight) ? Number((position.weight * 100).toFixed(8)) : "";
      input.setAttribute("aria-label", `${position.symbol} weight, percent`);
      input.dataset.weightSymbol = position.symbol;
      weight.append(input, el("span", "", "%"));
      const remove = el("button", "remove-position", "×");
      remove.type = "button";
      remove.dataset.removeSymbol = position.symbol;
      remove.title = `Remove ${position.symbol}`;
      remove.setAttribute("aria-label", `Remove ${position.symbol}`);
      row.append(identity, weight, remove);
      container.append(row);
    });
    renderPositionSummary();
  }

  function renderPositionSummary() {
    const tab = activeTab();
    if (!tab) return;
    const positions = tab.config.positions;
    const total = positions.reduce((sum, item) => sum + (finite(item.weight) ? item.weight : 0), 0);
    const valid = positions.length > 0 && Math.abs(total - 1) <= 1e-8 && positions.every((item) => finite(item.weight) && item.weight > 0);
    $("weight-total").textContent = percent(total, 2);
    $("weight-total").classList.toggle("invalid", !valid);
    $("weight-note").textContent = !positions.length ? "Add an asset to start your allocation."
      : valid ? "Fully allocated. Dollar amounts update as you edit."
      : positions.some((item) => !finite(item.weight) || item.weight <= 0) && Math.abs(total - 1) <= 1e-8 ? "Give each holding a positive weight, or remove it."
      : total > 1 ? `Reduce weights by ${percent(total - 1, 2)}, or normalize to 100%.`
      : `Allocate ${percent(1 - total, 2)} more, or normalize to 100%.`;
    $("holding-count").textContent = `${positions.length} asset${positions.length === 1 ? "" : "s"}`;
    $("holdings-editor-count").textContent = `${positions.length} assets`;
    const cells = positions.length * (tab.config.horizon_years || 0) * 12 * (tab.config.paths || 0);
    const limit = state.bootstrap?.limits?.return_cells || 24000000;
    $("simulation-budget-note").textContent = cells > limit
      ? `This selection exceeds the simulation memory limit. Reduce paths or the future horizon (${numberFormatter.format(cells)} of ${numberFormatter.format(limit)} return values).`
      : `${numberFormatter.format(cells)} simulated asset-return values. More paths use more memory; 4,000 is a useful starting size for large portfolios.`;
    $("simulation-budget-note").classList.toggle("warning-note", cells > limit);
    if ($("normalize-weights")) $("normalize-weights").disabled = !positions.length;
    if ($("equal-weights")) $("equal-weights").disabled = !positions.length;
    const bySymbol = new Map(positions.map((item) => [item.symbol, item]));
    document.querySelectorAll("[data-position-symbol]").forEach((item) => {
      const position = bySymbol.get(item.dataset.positionSymbol);
      item.textContent = position && finite(position.weight) && finite(tab.config.initial_capital)
        ? money(position.weight * tab.config.initial_capital) : "—";
    });
  }

  function removeAsset(symbol) {
    const tab = activeTab();
    const index = tab.config.positions.findIndex((item) => item.symbol === symbol);
    if (index < 0) return;
    tab.config.positions = window.PortfolioAllocation.remove(tab.config.positions, symbol);
    tab.config.duration_inputs = (tab.config.duration_inputs || []).filter((entry) => entry.symbol !== symbol);
    // Keep a valid remaining allocation fully invested, preserving relative weights.
    renderPositions();
    renderDurationInputs();
    markDirty(tab);
    const inputs = [...document.querySelectorAll("[data-weight-symbol]")];
    (inputs[Math.min(index, inputs.length - 1)] || $("asset-search")).focus();
    const valid = tab.config.positions.every((position) => finite(position.weight) && position.weight > 0);
    toast(!tab.config.positions.length ? `${symbol} removed. Add an asset to start again.`
      : valid ? `${symbol} removed. Remaining weights scaled to 100%.`
      : `${symbol} removed. Enter positive weights or choose Equal weight.`);
  }

  function normalizeWeights(equal = false) {
    const tab = activeTab();
    if (!tab.config.positions.length) return;
    try {
      tab.config.positions = equal ? window.PortfolioAllocation.equalize(tab.config.positions)
        : window.PortfolioAllocation.normalize(tab.config.positions);
    } catch (error) { toast(error.message, true); return; }
    renderPositions();
    markDirty(tab);
    toast(equal ? "Capital split equally, rounded to 0.01% and totaling 100%." : "Weights scaled proportionally to total 100%.");
  }

  function hideSearch() {
    clearTimeout(state.searchTimer);
    state.searchController?.abort();
    state.searchToken++;
    state.searchIndex = -1;
    $("search-results").hidden = true;
    $("search-results").replaceChildren();
    $("asset-search").setAttribute("aria-expanded", "false");
    $("asset-search").removeAttribute("aria-activedescendant");
  }

  function selectSearchOption(index) {
    const buttons = [...$("search-results").querySelectorAll("button:not(:disabled)")];
    if (!buttons.length) return;
    state.searchIndex = (index + buttons.length) % buttons.length;
    $("search-results").querySelectorAll("button").forEach((button) => { button.classList.remove("active"); button.setAttribute("aria-selected", "false"); });
    const chosen = buttons[state.searchIndex];
    chosen.classList.add("active");
    chosen.setAttribute("aria-selected", "true");
    $("asset-search").setAttribute("aria-activedescendant", chosen.id);
    chosen.scrollIntoView({ block: "nearest" });
  }

  async function searchAssets() {
    const tab = activeTab();
    const query = $("asset-search").value.trim();
    if (!tab || !query) { hideSearch(); return; }
    state.searchController?.abort();
    const controller = new AbortController();
    state.searchController = controller;
    const token = ++state.searchToken;
    state.searchIndex = -1;
    const results = $("search-results");
    results.replaceChildren();
    results.hidden = true;
    $("asset-search").setAttribute("aria-expanded", "false");
    $("asset-search").removeAttribute("aria-activedescendant");
    $("search-status").textContent = "Searching companies and tickers…";
    try {
      const data = await api(`/api/search?q=${encodeURIComponent(query)}&mode=${encodeURIComponent(tab.config.data_mode)}`, { signal: controller.signal });
      if (token !== state.searchToken || activeTab() !== tab || $("asset-search").value.trim() !== query) return;
      (data.results || []).slice(0, 12).forEach((asset, index) => {
        const button = el("button", "search-result");
        const exists = tab.config.positions.some((position) => position.symbol === asset.symbol);
        button.type = "button";
        button.id = `asset-result-${token}-${index}`;
        button.setAttribute("role", "option");
        button.setAttribute("aria-selected", "false");
        button.disabled = exists;
        const label = el("span");
        label.append(el("strong", "", asset.symbol), el("small", "", asset.name || `${asset.instrument_type || "Asset"} · ${asset.exchange || ""}`));
        button.append(label, el("span", "add-mark", exists ? "Added" : "+"));
        button.addEventListener("click", () => addAsset(asset));
        results.append(button);
      });
      results.hidden = !results.childElementCount;
      $("asset-search").setAttribute("aria-expanded", String(!results.hidden));
      $("search-status").textContent = data.warnings?.join(" ") || (results.childElementCount
        ? "Choose a matching security. Use ↑ / ↓ and Enter, or click."
        : tab.config.data_mode === "demo" ? "No match in the nine-asset demonstration dataset."
        : tab.config.data_mode === "csv" ? "No match in your configured CSV dataset."
        : "No matching security returned. Try its ticker or a more specific company name.");
    } catch (error) {
      if (error.name !== "AbortError" && token === state.searchToken && activeTab() === tab) $("search-status").textContent = error.message;
    }
  }

  function addAsset(asset) {
    const tab = activeTab();
    const symbol = String(asset.symbol).toUpperCase();
    if (tab.config.positions.some((position) => position.symbol === symbol)) { toast(`${symbol} is already in this portfolio.`); return; }
    const maxAssets = state.bootstrap.limits?.assets || 40;
    if (tab.config.positions.length >= maxAssets) { toast(`This version supports up to ${maxAssets} assets per portfolio.`, true); return; }
    try {
      tab.config.positions = window.PortfolioAllocation.add(tab.config.positions, symbol);
    } catch (error) { toast(error.message, true); return; }
    tab.names[symbol] = asset.name || symbol;
    hideSearch();
    $("asset-search").value = "";
    const added = tab.config.positions.find((position) => position.symbol === symbol);
    $("search-status").textContent = `${symbol} added at ${percent(added.weight, 2)}. Existing weights adjusted proportionally; you can edit them below.`;
    renderPositions();
    tab.holdingsExpanded = true;
    $("holdings-editor").open = true;
    renderDurationInputs();
    markDirty(tab);
    [...document.querySelectorAll("[data-weight-symbol]")].find((input) => input.dataset.weightSymbol === symbol)?.focus();
  }

  function syncChoiceTiles() {
    document.querySelectorAll("[data-choice-target]").forEach((button) => {
      const selected = String($(button.dataset.choiceTarget)?.value) === button.dataset.choiceValue;
      button.classList.toggle("active", selected);
      button.setAttribute("aria-pressed", String(selected));
    });
    if ($("horizon-custom-years")) $("horizon-custom-years").value = $("horizon-years").value;
    const months = Number($("block-months").value);
    const custom = ![1, 3, 6, 12].includes(months);
    $("block-length-note").textContent = (custom ? `Saved setting: ${months} months. ` : "")
      + (months === 1 ? "Samples one month at a time, keeping all assets together. Month-to-month patterns are not retained."
        : `Samples ${months} consecutive months together, keeping all assets together. Patterns across joined blocks are not retained.`)
      + (custom ? " Choose a tile to change it." : "");
  }

  function ensureValidForm() {
    const invalidWeight = [...document.querySelectorAll("[data-weight-symbol]")].find((input) => !input.validity.valid);
    if (invalidWeight) $("holdings-editor").open = true;
    if (!$("portfolio-form").reportValidity()) return false;
    const tab = activeTab();
    const total = tab.config.positions.reduce((sum, item) => sum + (item.weight || 0), 0);
    if (!tab.config.positions.length || Math.abs(total - 1) > 1e-8 || tab.config.positions.some((position) => !finite(position.weight) || position.weight <= 0)) {
      tab.error = "Add at least one asset with a positive weight. All weights must total 100%.";
      renderStatus();
      $("weight-total").scrollIntoView({ behavior: "smooth", block: "center" });
      return false;
    }
    const cells = tab.config.positions.length * tab.config.horizon_years * 12 * tab.config.paths;
    if (cells > (state.bootstrap.limits?.return_cells || 24000000)) {
      tab.error = "Reduce simulated paths or the future horizon to fit this portfolio within the memory limit.";
      document.querySelector(".advanced-settings").open = true;
      renderStatus();
      $("simulation-paths").focus();
      return false;
    }
    for (const input of document.querySelectorAll("#duration-inputs input, #duration-inputs select")) {
      if (!input.reportValidity()) return false;
    }
    return true;
  }

  async function runAnalysis(event) {
    event?.preventDefault();
    const tab = activeTab();
    if (!tab || state.tabs.some((item) => item.running) || !ensureValidForm()) return;
    const config = clone(tab.config);
    const snapshot = fingerprint(config);
    const request = ++tab.request;
    tab.running = true;
    tab.error = null;
    renderStatus();
    // Load charts alongside the calculation, without delaying the initial editor.
    void loadChartLibrary().catch(() => {});
    try {
      const result = await api("/api/analyze", { method: "POST", body: JSON.stringify(config) });
      if (!state.tabs.includes(tab) || request !== tab.request) return;
      if (fingerprint(tab.config) !== snapshot) {
        tab.needsRun = true;
        if (activeTab() === tab) toast("Settings changed during analysis. Run again for the current allocation.");
        return;
      }
      tab.result = result;
      tab.resultSnapshot = snapshot;
      tab.needsRun = false;
      tab.visibleAssets = allSymbols(result);
      tab.correlationAssets = topSymbols(result, 8);
      tab.tableView = "selected";
      (result.provenance || []).forEach((asset) => { tab.names[asset.symbol] = asset.name || asset.symbol; });
      if (activeTab() === tab) {
        renderResults();
        toast(isStale(tab) ? "Analysis finished. Your later edits still need a new run." : "Analysis complete.");
      }
    } catch (error) {
      tab.error = error.message;
      if (activeTab() === tab) toast(error.message, true);
    } finally {
      tab.running = false;
      renderStatus();
    }
  }

  async function savePortfolio() {
    const tab = activeTab();
    if (!tab || tab.saving || !ensureValidForm()) return;
    const snapshot = clone(tab.config);
    tab.saving = true;
    renderStatus();
    try {
      const data = await api("/api/portfolios", { method: "POST", body: JSON.stringify({ ...(tab.saved ? { id: tab.id } : {}), name: snapshot.name, config: snapshot }) });
      const saved = data.portfolio;
      const oldId = tab.id;
      tab.id = saved.id;
      tab.saved = true;
      tab.savedSnapshot = fingerprint(snapshot);
      tab.dirty = fingerprint(tab.config) !== tab.savedSnapshot;
      tab.migrationNote = null;
      if (state.active === oldId) { state.active = tab.id; rememberActive(); }
      renderTabs();
      toast(`Saved “${snapshot.name}”.`);
    } catch (error) { toast(error.message, true); }
    finally { tab.saving = false; renderStatus(); }
  }

  function renderDurationInputs() {
    const tab = activeTab();
    const container = $("duration-inputs");
    container.replaceChildren();
    (tab.config.duration_inputs || []).forEach((entry, index) => {
      const row = el("div", "duration-row");
      const grid = el("div", "duration-grid");
      const createField = (key, labelText, type, options = null) => {
        const wrapper = el("div");
        const id = `duration-${index}-${key}`;
        const label = el("label", "", labelText);
        label.htmlFor = id;
        const input = el(type === "select" ? "select" : "input");
        input.id = id;
        input.dataset.durationIndex = String(index);
        input.dataset.durationKey = key;
        input.required = true;
        if (type === "select") options.forEach(([value, text]) => { const option = el("option", "", text); option.value = value; input.append(option); });
        else input.type = type;
        input.value = entry[key] ?? "";
        if (key === "duration") { input.min = "0.01"; input.max = "40"; input.step = "0.01"; }
        if (key === "source") { input.maxLength = 300; input.placeholder = "Issuer document or source URL"; }
        wrapper.append(label, input);
        return wrapper;
      };
      grid.append(
        createField("symbol", "Bond holding", "select", tab.config.positions.map((position) => [position.symbol, position.symbol])),
        createField("yield_type", "Yield basis", "select", [["nominal", "Nominal"], ["real", "Real (TIPS)"]]),
        createField("duration", "Duration, years", "number"),
        createField("as_of", "Source as of", "date"),
      );
      const source = createField("source", "Source · user-supplied assumption", "text");
      source.classList.add("source-field");
      const remove = el("button", "remove-duration", "×");
      remove.type = "button";
      remove.dataset.removeDuration = String(index);
      remove.setAttribute("aria-label", `Remove duration input ${index + 1}`);
      row.append(grid, source, remove);
      container.append(row);
    });
    $("add-duration").disabled = !tab.config.positions.length;
  }

  function baseLayout(overrides = {}) {
    return {
      autosize: true,
      paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
      font: { family: "Inter, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif", color: "#a2b5c5", size: 13 },
      colorway: COLORS,
      margin: { l: 58, r: 24, t: 20, b: 44 },
      hoverlabel: { bgcolor: "#152735", bordercolor: "#456173", font: { color: "#e2edf4", size: 14 } },
      xaxis: { gridcolor: "#233545", zeroline: false, tickfont: { size: 12 }, showline: false, automargin: true, fixedrange: true },
      yaxis: { gridcolor: "#233545", zeroline: false, tickfont: { size: 12 }, automargin: true, fixedrange: true },
      showlegend: false,
      ...overrides,
    };
  }

  // Small charts retain hover detail but have no overlay toolbar or PNG button.
  const plotConfig = { responsive: false, displaylogo: false, displayModeBar: false, scrollZoom: false, doubleClick: false };
  const chartJobs = new Map();
  const chartBusy = new Set();
  const chartWidths = new Map();
  let resizeFrame = null;

  function resetMainView() {
    state.chartRange = "focus";
    state.chartRevision++;
    const result = activeTab()?.result;
    if (result) renderMainChart(result);
  }

  async function drawChart(id) {
    if (chartBusy.has(id)) return;
    const node = $(id);
    const job = chartJobs.get(id);
    if (!node || !job || node.getBoundingClientRect().width < 1 || node.closest("[hidden]")) return;
    chartBusy.add(id);
    try {
      await loadChartLibrary();
      if (chartJobs.get(id) !== job || node.closest("[hidden]")) return;
      const width = Math.floor(node.getBoundingClientRect().width);
      const height = Math.round(node.getBoundingClientRect().height);
      await Plotly.react(node, job.traces, { ...job.layout, width, height }, plotConfig);
      chartWidths.set(id, width);
      if (id === "main-chart") {
        node.removeAllListeners("plotly_doubleclick");
        node.on("plotly_doubleclick", resetMainView);
      }
    } catch (error) {
      node.replaceChildren(el("p", "inline-empty", `Could not draw this chart: ${error.message}`));
    } finally {
      chartBusy.delete(id);
      if (chartJobs.get(id) !== job) requestAnimationFrame(() => drawChart(id));
    }
  }

  const chartObserver = typeof ResizeObserver === "undefined" ? null : new ResizeObserver((entries) => {
    if (!entries.some((entry) => entry.contentRect.width > 0 && Math.abs(entry.contentRect.width - (chartWidths.get(entry.target.id) || 0)) > 1)) return;
    cancelAnimationFrame(resizeFrame);
    resizeFrame = requestAnimationFrame(() => {
      if (state.rateHistory && $("treasury-history-section").open) renderRateHistory();
      const result = activeTab()?.result;
      if (!result || $("results").hidden) return;
      renderMainChart(result);
      renderAllocation(result);
      renderSectors(result);
      renderSecondaryCharts(result);
      renderRates(result);
    });
  });

  function plot(id, traces, layout) {
    const node = $(id);
    if (!window.Plotly) node.replaceChildren(el("p", "inline-empty", "Loading chart…"));
    if (!chartJobs.has(id)) chartObserver?.observe(node);
    chartJobs.set(id, { traces, layout });
    drawChart(id);
  }

  function extent(arrays) {
    let low = Infinity;
    let high = -Infinity;
    arrays.forEach((values) => values.forEach((value) => {
      if (finite(value) && value > 0) { low = Math.min(low, value); high = Math.max(high, value); }
    }));
    return finite(low) && finite(high) ? [low, high] : [90, 110];
  }

  function labelLines(value, maxLength = 19) {
    const words = String(value).split(/\s+/);
    const lines = [];
    let line = "";
    words.forEach((word) => {
      if (line && line.length + word.length + 1 > maxLength) { lines.push(plotText(line)); line = word; }
      else line += (line ? " " : "") + word;
    });
    if (line) lines.push(plotText(line));
    return lines.join("<br>");
  }

  function metricCard(label, value, note, color = "") {
    const item = el("div", "metric");
    item.append(el("div", "metric-label", label), el("div", `metric-value ${color}`, value), el("div", "metric-note", note));
    return item;
  }

  function riskFreeNote(result) {
    const riskFree = result.history.risk_free;
    if (riskFree?.mode === "historical" && riskFree.available) return "Historical 3-month Treasury proxy";
    if (riskFree?.mode === "manual" || finite(result.config.risk_free_rate)) return `${percent(result.config.risk_free_rate)} effective annual override`;
    return "Historical Treasury proxy unavailable";
  }

  function allSymbols(result) {
    return result.config.positions.map((position) => position.symbol);
  }

  function topSymbols(result, count) {
    return [...result.config.positions].sort((a, b) => b.weight - a.weight).slice(0, count).map((position) => position.symbol);
  }

  function renderAssetSelectors(result) {
    const tab = activeTab();
    tab.visibleAssets ??= allSymbols(result);
    tab.correlationAssets ||= topSymbols(result, 8);
    const makeOptions = (selected, dataKey) => result.config.positions.map((position, index) => {
      const label = el("label", "asset-option");
      const input = el("input");
      input.type = "checkbox";
      input.checked = selected.includes(position.symbol);
      input.dataset[dataKey] = position.symbol;
      const swatch = el("i", "asset-option-swatch");
      swatch.style.background = assetColor(index);
      label.append(input, swatch, el("span", "", position.symbol));
      return label;
    });
    $("asset-line-options").replaceChildren(...makeOptions(tab.visibleAssets, "lineSymbol"));
    $("correlation-options").replaceChildren(...makeOptions(tab.correlationAssets, "correlationSymbol"));
    $("asset-line-count").textContent = `${tab.visibleAssets.length} of ${result.config.positions.length} shown`;
    $("correlation-count").textContent = `${tab.correlationAssets.length} of ${result.config.positions.length} shown`;
  }

  function renderMetrics(result) {
    const metrics = result.history.metrics;
    const riskFree = result.config.risk_free_rate;
    $("metrics-grid").replaceChildren(
      metricCard("Annualized return", percent(metrics.cagr), "Historical CAGR", metrics.cagr >= 0 ? "positive" : "negative"),
      metricCard("Cumulative return", percent(metrics.cumulative_return), `${result.config.lookback_years}-year return`, metrics.cumulative_return >= 0 ? "positive" : "negative"),
      metricCard("Annualized volatility", percent(metrics.annualized_volatility), "Monthly sample × √12"),
      metricCard("Maximum drawdown", percent(metrics.max_drawdown), "Monthly return index", "negative"),
      metricCard("Sharpe ratio", numeric(metrics.sharpe_ratio), riskFreeNote(result)),
    );
  }

  function renderMainChart(result) {
    const history = result.history;
    const projection = result.projection;
    $("chart-model-label").textContent = `Joint bootstrap · ${blockLabel(projection.model?.block_months)}`;
    const initial = result.config.initial_capital;
    const toIndex = (values) => values.map((value) => value / initial * 100);
    const dates = projection.dates;
    const quantiles = projection.quantiles;
    const bandMode = state.chartView === "bands";
    const visibleAssets = new Set(activeTab().visibleAssets ?? allSymbols(result));
    const surface = projection.heatmap_log || projection.heatmap;
    const logBins = surface?.binning === "logarithmic";
    const width = $("main-chart").getBoundingClientRect().width;
    $("main-chart").style.height = width < 600 ? "390px" : "470px";
    const traces = [];
    if (!bandMode && surface?.mass?.length) {
      const z = surface.mass.map((row) => row.slice(1));
      let peak = 0;
      z.forEach((row) => row.forEach((value) => { if (finite(value)) peak = Math.max(peak, value); }));
      // Explicit edge arrays preserve the true unequal dollar widths of log bins.
      // Month t's probability fills its preceding monthly interval; the tooltip gives its endpoint.
      const customdata = z.map((row, i) => row.map((_, j) => [surface.edges[i], surface.edges[i + 1], dates[j + 1]]));
      traces.push({ type: "heatmap", x: dates, y: toIndex(surface.edges), z, customdata,
        name: "Simulated distribution", zsmooth: false, hoverongaps: false,
        colorscale: [[0, "rgba(12,26,36,0)"], [.02, "#123a40"], [.08, "#1e5b5c"], [.2, "#2f8779"], [.45, "#57b599"], [.75, "#97d8b4"], [1, "#e3efc1"]],
        zmin: 0, zmax: peak || 1, showscale: false,
        hovertemplate: "%{customdata[2]|%b %Y}<br>Wealth bin: %{customdata[0]:$,.0f} – %{customdata[1]:$,.0f}<br>Probability in this bin: %{z:.2%}<extra></extra>",
      });
    }
    const lineHover = (name) => `${name}: %{customdata:$,.0f}<extra></extra>`;
    traces.push({ x: dates, y: toIndex(quantiles.p05), mode: "lines", line: { width: bandMode ? 0 : 1.3, color: "#96d1bb", dash: "dot" }, name: "5th percentile", showlegend: false, hovertemplate: lineHover("5th percentile"), customdata: quantiles.p05 });
    traces.push({ x: dates, y: toIndex(quantiles.p95), mode: "lines", line: { width: bandMode ? 0 : 1.3, color: "#96d1bb", dash: "dot" }, fill: bandMode ? "tonexty" : "none", fillcolor: "rgba(83,174,147,0.18)", name: "95th percentile", hovertemplate: lineHover("95th percentile"), customdata: quantiles.p95 });
    if (bandMode) {
      traces.push({ x: dates, y: toIndex(quantiles.p25), mode: "lines", line: { width: 0 }, name: "25th percentile", hovertemplate: lineHover("25th percentile"), customdata: quantiles.p25 });
      traces.push({ x: dates, y: toIndex(quantiles.p75), mode: "lines", line: { width: 0 }, fill: "tonexty", fillcolor: "rgba(115,222,185,0.23)", name: "75th percentile", hovertemplate: lineHover("75th percentile"), customdata: quantiles.p75 });
    }
    result.config.positions.forEach(({ symbol }, i) => {
      if (visibleAssets.has(symbol)) traces.push({ x: history.dates, y: history.asset_indices[symbol], name: plotText(symbol), mode: "lines", opacity: .85, line: { color: assetColor(i), width: 1.5 }, hovertemplate: `${plotText(symbol)} index: %{y:.1f}<extra></extra>` });
    });
    traces.push({ x: history.dates, y: history.portfolio_index, name: "Portfolio history", mode: "lines", line: { color: "#edf4f8", width: 2.2 }, hovertemplate: "Portfolio index: %{y:.1f}<extra></extra>" });
    traces.push({ x: dates, y: toIndex(quantiles.p50), name: "Median outcome", mode: "lines", line: { color: "#7ee0c2", width: 2.5 }, customdata: quantiles.p50, hovertemplate: lineHover("Median") });
    traces.push({ x: dates, y: toIndex(projection.contributed), name: "Capital contributed", mode: "lines", line: { color: "#dcc08f", width: 1.5, dash: "dot" }, customdata: projection.contributed, hovertemplate: lineHover("Contributed") });
    const allValues = [history.portfolio_index, ...[...visibleAssets].map((symbol) => history.asset_indices[symbol]), toIndex(quantiles.p05), toIndex(quantiles.p95), toIndex(projection.contributed), [100]];
    if (state.chartRange === "full" && surface?.edges) allValues.push(toIndex(surface.edges));
    const [low, high] = extent(allValues);
    const logarithmic = state.chartScale === "log";
    const padding = Math.max(Math.log10(high) - Math.log10(low), .2) * .07;
    const range = logarithmic ? [Math.log10(low) - padding, Math.log10(high) + padding] : [0, high * 1.08];
    const end = history.dates.at(-1);
    const layout = baseLayout({
      margin: { l: width < 600 ? 53 : 68, r: 22, t: 40, b: 48 },
      dragmode: "zoom",
      xaxis: { type: "date", gridcolor: "#233545", nticks: width < 600 ? 5 : 8, tickformat: "%Y", tickfont: { size: 12 }, range: [history.dates[0], dates.at(-1)], autorange: false, fixedrange: false, automargin: true },
      yaxis: { type: logarithmic ? "log" : "linear", title: { text: logarithmic ? "Index · logarithmic" : "Index · linear", font: { size: 12 }, standoff: 12 }, gridcolor: "#233545", range, autorange: false, tickfont: { size: 12 }, tickformat: "~s", zeroline: false, automargin: true, fixedrange: false, nticks: 7 },
      hovermode: bandMode ? "x unified" : "closest", showlegend: false,
      shapes: [{ type: "line", xref: "x", yref: "paper", x0: end, x1: end, y0: 0, y1: 1, line: { color: "#96afc0", width: 1, dash: "dot" } }],
      annotations: [{ x: end, y: 1.08, xref: "x", yref: "paper", text: "ANCHOR · 100", showarrow: false, font: { size: 11, color: "#b1c7d6" }, bgcolor: "#101923" }],
      uirevision: `${result.run_id || "run"}-${state.chartView}-${state.chartScale}-${state.chartRange}-${state.chartRevision}`,
    });
    plot("main-chart", traces, layout);
    const legend = $("main-chart-legend");
    if (legend) {
      const items = result.config.positions.map(({ symbol }, i) => [symbol, assetColor(i)]).filter(([symbol]) => visibleAssets.has(symbol));
      items.push(["Portfolio history", "#edf4f8"], ["Median outcome", "#7ee0c2"], ["Capital contributed", "#dcc08f"], [bandMode ? "5–95% / 25–75% bands" : "5th / 95th percentiles", "#96d1bb"]);
      legend.replaceChildren(...items.map(([label, color]) => {
        const item = el("span", "chart-legend-item");
        const swatch = el("i", "legend-line");
        swatch.style.background = color;
        item.append(swatch, document.createTextNode(label));
        return item;
      }));
    }
    document.querySelectorAll("[data-chart-scale]").forEach((button) => {
      const selected = button.dataset.chartScale === state.chartScale;
      button.classList.toggle("active", selected);
      button.setAttribute("aria-pressed", String(selected));
    });
    $("chart-full-range").textContent = state.chartRange === "full" ? "Focus on 5–95%" : "All simulated outcomes";
    $("chart-full-range").setAttribute("aria-pressed", String(state.chartRange === "full"));
    $("chart-view-note").textContent = (logarithmic ? "Log scale shows proportional changes. " : "Linear scale shows equal index changes. ")
      + (state.chartRange === "full" ? "The range includes every simulated outcome. " : "View fits history, deposits, and P5–P95; select All simulated outcomes for the full range. ")
      + (bandMode ? "Drag to zoom; Reset view restores the default. Axes refit each run; compare the dollar percentiles below." : `Color = probability per ${logBins ? "logarithmic" : "equal-dollar"} value bin (${surface?.centers?.length || 0} bins), not density per dollar. Axes and colors refit each run; compare the dollar percentiles below.`);
    $("chart-anchor").textContent = `History ends ${dateLabel(result.as_of || end)}. Future starts at ${money(initial)}. All historical lines meet at 100 by normalization.`;
  }

  function renderOutcomes(result) {
    const end = result.projection.ending;
    const quantiles = result.projection.quantiles;
    const final = (key) => finite(end[key]) ? end[key] : quantiles[key].at(-1);
    const contributed = finite(end.contributed) ? end.contributed : result.projection.contributed.at(-1);
    const medianGain = finite(end.median_gain) ? end.median_gain : final("p50") - contributed;
    const cards = [["5th percentile", final("p05"), "Lower simulated outcome", ""], ["Median outcome", final("p50"), "50th percentile", "median"], ["95th percentile", final("p95"), "Higher simulated outcome", ""], ["Capital contributed", contributed, "Starting capital + deposits", ""]];
    $("outcome-grid").replaceChildren(...cards.map(([label, value, note, className]) => {
      const item = el("div", `outcome ${className}`);
      item.append(el("p", "outcome-label", label), el("p", "outcome-value", money(value)), el("p", "outcome-note", note));
      return item;
    }));
    const footer = $("outcome-footer");
    footer.replaceChildren();
    const gain = el("span", "", "Median gain above contributions: ");
    gain.append(el("strong", "", money(medianGain)));
    footer.append(gain);
    if (finite(end.loss_probability)) {
      const loss = el("span", "", "Paths ending below contributed capital: ");
      loss.append(el("strong", "", percent(end.loss_probability)));
      footer.append(loss);
    }
    const model = result.projection.model;
    $("model-label").textContent = `${blockLabel(model.block_months).toUpperCase()} · ${numberFormatter.format(model.paths || result.config.paths)} PATHS · ${result.config.horizon_years} YEARS · SEED ${model.seed ?? result.config.seed}`;
  }

  function renderAllocation(result) {
    const allocation = result.exposure.allocation;
    $("allocation-count").textContent = `${allocation.length} ASSETS`;
    plot("allocation-chart", [{ type: "pie", labels: allocation.map((item) => plotText(item.symbol)), values: allocation.map((item) => item.weight), hole: .76, sort: false, direction: "clockwise", rotation: 18, textinfo: "none", marker: { colors: allocation.map((_, index) => assetColor(index)), line: { color: "#101923", width: allocation.length > 15 ? 1 : 3 } }, showlegend: false, hovertemplate: "%{label}<br>%{percent}<extra></extra>" }], baseLayout({ margin: { t: 8, b: 15, l: 30, r: 30 }, annotations: [{ text: money(result.config.initial_capital), x: .5, y: .54, showarrow: false, font: { color: "#e2edf3", size: 21 } }, { text: "STARTING CAPITAL", x: .5, y: .38, showarrow: false, font: { color: "#6a879c", size: 8 } }] }));
    $("allocation-legend").replaceChildren(...allocation.map((item, index) => {
      const row = el("div", "allocation-legend-item");
      const label = el("span", "allocation-legend-label");
      const chip = el("i", "color-chip");
      chip.style.background = assetColor(index);
      label.append(chip, el("span", "ticker", item.symbol));
      row.append(label, el("span", "percentage", percent(item.weight)));
      row.title = item.name || item.symbol;
      return row;
    }));
  }

  function renderSectors(result) {
    const exposure = result.exposure;
    const equityKnown = finite(exposure.equity_weight) && exposure.equity_weight > 0;
    $("sector-denominator").querySelector('[value="equity"]').disabled = !equityKnown;
    if (!equityKnown && $("sector-denominator").value === "equity") $("sector-denominator").value = "portfolio";
    const useEquity = $("sector-denominator").value === "equity" && equityKnown;
    const denominator = useEquity ? exposure.equity_weight : 1;
    const sectors = [...(exposure.sectors || [])].filter((item) => finite(item.weight) && item.weight > 0).sort((a, b) => a.weight - b.weight);
    const chart = $("sector-chart");
    chart.style.height = `${Math.max(250, sectors.length * 43 + 70)}px`;
    if (sectors.length) {
      const values = sectors.map((item) => item.weight / denominator);
      const labels = sectors.map((item) => plotText(item.sector));
      const narrow = chart.getBoundingClientRect().width < 410;
      plot("sector-chart", [{ type: "bar", orientation: "h", x: values, y: labels,
        text: values.map((value) => percent(value, 1)), textposition: "outside", textfont: { size: 12, color: "#d8e6ef" }, cliponaxis: false,
        marker: { color: sectors.map((_, i) => i === sectors.length - 1 ? "#7ee0c2" : "#4c8290") },
        hovertemplate: "%{y}<br>%{x:.2%}<extra></extra>", width: .58 }], baseLayout({
          margin: { l: narrow ? 116 : 145, r: 20, t: 15, b: 42 },
          xaxis: { tickformat: ".0%", gridcolor: "#233545", zeroline: false, tickfont: { size: 12 }, range: [0, Math.max(...values, .01) * 1.23], autorange: false, fixedrange: true, nticks: 5, automargin: true },
          yaxis: { type: "category", tickmode: "array", tickvals: labels, ticktext: sectors.map((item) => labelLines(item.sector, narrow ? 15 : 20)), tickfont: { size: 12 }, automargin: true, showgrid: false, fixedrange: true },
        }));
    } else {
      chartJobs.delete("sector-chart");
      if (window.Plotly) Plotly.purge(chart);
      chart.replaceChildren(el("div", "inline-empty", "No sector data with a verified denominator is available. The portfolio calculation still works."));
    }
    $("sector-coverage").textContent = `${percent(exposure.sector_coverage)} of the whole portfolio has known sector classification. Bars use ${useEquity ? "the known total equity sleeve" : "the whole portfolio"} as the denominator; uncovered exposure is not redistributed.`;
  }

  function renderExposure(result) {
    const tab = activeTab();
    const exposure = result.exposure;
    const selectedView = tab.tableView !== "underlying";
    const query = tab.tableFilter.trim().toLowerCase();
    const allocation = new Map(exposure.allocation.map((asset) => [asset.symbol, asset]));
    const provenance = new Map((result.provenance || []).map((asset) => [asset.symbol, asset]));
    const companies = new Map((exposure.companies || []).map((company) => [company.symbol, company]));
    const assetClassLabels = { equity: "Equity", nominal_treasury: "Nominal Treasury fund", tips: "TIPS fund", bond: "Bond fund", unknown: "Classification unavailable" };
    const selectedRows = result.config.positions.map((position) => {
      const metrics = result.history.asset_metrics?.[position.symbol] || {};
      const asset = allocation.get(position.symbol) || {};
      const info = provenance.get(position.symbol) || {};
      return { ...position, ...metrics, name: metrics.name || asset.name || info.name || position.symbol,
        sector: companies.get(position.symbol)?.sector || "", asset_type: info.instrument_type || "",
        asset_class_label: assetClassLabels[asset.asset_class] || "Classification unavailable" };
    });
    const allRows = selectedView ? selectedRows : (exposure.companies || []);
    const rows = allRows.filter((row) => `${row.symbol} ${row.name || ""} ${row.sector || ""} ${row.asset_class_label || ""}`.toLowerCase().includes(query));
    rows.sort((a, b) => {
      const key = tab.tableSort;
      if (key === "symbol") return a.symbol.localeCompare(b.symbol) * (tab.tableDirection === "asc" ? 1 : -1);
      const av = a[key];
      const bv = b[key];
      if (!finite(av)) return finite(bv) ? 1 : 0;
      if (!finite(bv)) return -1;
      return (av - bv) * (tab.tableDirection === "asc" ? 1 : -1);
    });
    $("holdings-filter").value = tab.tableFilter;
    $("holdings-sort").value = tab.tableSort;
    $("holdings-sort-direction").textContent = tab.tableDirection === "asc" ? "Ascending" : "Descending";
    [...$("holdings-sort").options].forEach((option) => { option.disabled = !selectedView && !["symbol", "weight"].includes(option.value); });
    document.querySelectorAll("[data-holdings-view]").forEach((button) => {
      const selected = button.dataset.holdingsView === tab.tableView;
      button.classList.toggle("active", selected);
      button.setAttribute("aria-pressed", String(selected));
    });
    $("selected-holdings-view").hidden = !selectedView;
    $("underlying-holdings-view").hidden = selectedView;
    $("company-coverage").textContent = selectedView ? `${selectedRows.length} SELECTED ASSETS` : `${percent(exposure.company_coverage)} KNOWN EQUITY-SECURITY COVERAGE`;
    $("holdings-view-note").textContent = selectedView
      ? "Only the stocks and ETFs you selected, including bond funds. Each security's historical metrics use the same aligned return window as the portfolio."
      : "Known underlying equity exposures are shown separately. Names appearing through an ETF are indirect holdings, not additional selections; their individual historical metrics are not attributed to your portfolio.";
    const body = selectedView ? $("holdings-rows") : $("company-rows");
    body.replaceChildren(...rows.map((rowData) => {
      const row = el("tr");
      const identity = el("td");
      identity.append(el("strong", "", rowData.symbol), el("small", "", rowData.name || rowData.symbol));
      if (selectedView) {
        identity.append(el("small", "asset-class-note", [rowData.asset_type, rowData.sector || rowData.asset_class_label].filter(Boolean).join(" · ")));
        row.append(identity, el("td", "", percent(rowData.weight, 2)));
        ["cumulative_return", "cagr", "annualized_volatility", "sharpe_ratio", "max_drawdown"].forEach((key) => {
          const cell = el("td", "", key === "sharpe_ratio" ? numeric(rowData[key]) : percent(rowData[key]));
          if (!finite(rowData[key])) cell.title = key === "sharpe_ratio" ? result.history.risk_free?.reason || "Unavailable or undefined for this return series." : "Metric unavailable.";
          row.append(cell);
        });
      } else {
        const indirectSources = (rowData.sources || []).filter((source) => source !== rowData.symbol);
        if (rowData.indirect_weight > 0) identity.append(el("small", "indirect-label", `Indirect via ${indirectSources.join(", ") || "disclosed fund holdings"}${rowData.direct_weight > 0 ? "; also directly selected" : ""}`));
        else identity.append(el("small", "", "Directly selected holding"));
        row.append(identity, el("td", "", percent(rowData.direct_weight, 2)), el("td", "", percent(rowData.indirect_weight, 2)), el("td", "", percent(rowData.weight, 2)));
      }
      return row;
    }));
    if (!rows.length) {
      const row = el("tr");
      const cell = el("td", "", query ? "No holdings match this filter." : "No disclosed underlying equity holdings are available.");
      cell.colSpan = selectedView ? 7 : 4;
      row.append(cell);
      body.append(row);
    }
    $("holdings-table-note").textContent = selectedView
      ? `Showing ${rows.length} of ${selectedRows.length} selected assets. ${riskFreeNote(result)} for Sharpe; unavailable metrics remain blank. Returns use adjusted prices, and drawdowns are sampled monthly.`
      : `Showing ${rows.length} of ${allRows.length} known equity securities. Coverage refers to the whole portfolio. Unknown fund holdings are not redistributed or treated as additional selections.`;
    $("fund-details").replaceChildren(...(exposure.funds || []).map((fund) => {
      const details = el("details");
      const summary = el("summary");
      summary.append(el("span", "", `${fund.symbol} · disclosed fund holdings`), el("span", "fund-coverage", `${percent(fund.coverage)} of fund`));
      const meta = el("p", "fund-meta", `Snapshot as of: ${dateLabel(fund.as_of)} · Retrieved: ${dateLabel(fund.retrieved_at)} · ${fund.source || "Source not supplied"}`);
      const holdings = el("div", "fund-holdings");
      (fund.holdings || []).forEach((holding) => {
        const line = el("div", "fund-holding");
        line.append(el("span", "", `${holding.symbol} · ${holding.name || holding.symbol}`), el("span", "", percent(holding.weight, 2)));
        holdings.append(line);
      });
      if (!fund.holdings?.length) holdings.append(el("p", "field-note", "No holding weights were supplied by this source."));
      details.append(summary, meta, holdings);
      if (fund.warnings?.length) details.append(el("p", "fund-meta", fund.warnings.join(" ")));
      return details;
    }));
    renderWarnings("exposure-warnings", exposure.warnings || []);
  }

  function renderSecondaryCharts(result) {
    const drawdowns = result.history.drawdown;
    const minimum = Math.min(...drawdowns.filter(finite), -.01);
    const matrixWidth = $("correlation-chart").getBoundingClientRect().width;
    const pairedHeight = Math.max(320, Math.min(620, matrixWidth + (result.history.correlation.symbols.length > 6 ? 38 : 0)));
    $("drawdown-chart").style.height = `${pairedHeight}px`;
    plot("drawdown-chart", [{ x: result.history.dates, y: drawdowns, type: "scatter", mode: "lines", line: { color: "#e2a19c", width: 1.8 }, fill: "tozeroy", fillcolor: "rgba(196,126,121,0.14)", hovertemplate: "%{x|%b %Y}<br>Drawdown: %{y:.2%}<extra></extra>" }], baseLayout({
      margin: { l: 59, r: 23, t: 20, b: 45 },
      xaxis: { type: "date", gridcolor: "#233545", tickformat: "%Y", nticks: 5, tickfont: { size: 12 }, range: [result.history.dates[0], result.history.dates.at(-1)], autorange: false, fixedrange: true, automargin: true },
      yaxis: { tickformat: ".0%", gridcolor: "#233545", zeroline: true, zerolinecolor: "#526a7d", range: [minimum * 1.1, .005], autorange: false, tickfont: { size: 12 }, fixedrange: true, automargin: true },
    }));
    const correlation = result.history.correlation;
    const selected = new Set(activeTab().correlationAssets || topSymbols(result, 8));
    const indices = correlation.symbols.map((symbol, index) => selected.has(symbol) ? index : -1).filter((index) => index >= 0);
    const symbols = indices.map((index) => plotText(correlation.symbols[index]));
    const matrix = indices.map((i) => indices.map((j) => correlation.matrix[i][j]));
    if (!symbols.length) {
      chartJobs.delete("correlation-chart");
      if (window.Plotly) Plotly.purge("correlation-chart");
      $("correlation-chart").replaceChildren(el("p", "inline-empty", "Choose assets above to display their historical return correlations."));
      return;
    }
    const width = $("correlation-chart").getBoundingClientRect().width;
    $("correlation-chart").style.height = `${Math.max(320, Math.min(620, width + (symbols.length > 6 ? 38 : 0)))}px`;
    plot("correlation-chart", [{ type: "heatmap", x: symbols, y: symbols, z: matrix, zmin: -1, zmax: 1, zmid: 0,
      colorscale: [[0, "#a96673"], [.5, "#172635"], [1, "#64b69b"]], xgap: 2, ygap: 2,
      text: matrix.map((row) => row.map((value) => finite(value) ? value.toFixed(2) : "—")),
      texttemplate: symbols.length > 8 && width < 410 ? "" : "%{text}", textfont: { size: symbols.length > 8 ? 10 : 12, color: "#f2f7fa" },
      showscale: false, hoverongaps: false, hovertemplate: "%{y} / %{x}<br>Correlation: %{z:.2f}<extra></extra>" }], baseLayout({
        margin: { l: 66, r: 20, t: 15, b: symbols.length > 5 ? 66 : 47 },
        xaxis: { type: "category", categoryorder: "array", categoryarray: symbols, tickfont: { size: 12 }, tickangle: symbols.length > 5 ? -40 : 0, side: "bottom", showgrid: false, fixedrange: true, automargin: true, constrain: "domain" },
        yaxis: { type: "category", categoryorder: "array", categoryarray: symbols, tickfont: { size: 12 }, autorange: "reversed", showgrid: false, fixedrange: true, automargin: true, scaleanchor: "x", scaleratio: 1, constrain: "domain" },
      }));
  }

  function renderRates(result) {
    const rates = result?.rates;
    const available = Boolean(rates?.available && rates.surface?.values?.length);
    $("rates-empty").hidden = available;
    $("rates-results").hidden = !available;
    if (available) {
      const surface = rates.surface;
      const bound = Math.max(...surface.values.flat().filter(finite).map(Math.abs), 1);
      plot("rates-chart", [{ type: "heatmap", x: surface.nominal_bps, y: surface.real_bps, z: surface.values, zmin: -bound, zmax: bound, zmid: 0, colorscale: [[0, "#a86068"], [.5, "#172b39"], [1, "#6fbaa3"]], colorbar: { thickness: 9, len: .8, tickprefix: "$", tickformat: ",.0f", outlinewidth: 0, tickfont: { size: 9 } }, hovertemplate: "Nominal shift: %{x} bp<br>Real shift: %{y} bp<br>Covered price change: %{z:$,.0f}<extra></extra>" }], baseLayout({ margin: { l: 70, r: 50, t: 12, b: 55 }, xaxis: { title: { text: "Nominal yield shift (basis points)", font: { size: 10 }, standoff: 10 }, tickfont: { size: 10 }, zeroline: false }, yaxis: { title: { text: "Real yield shift (basis points)", font: { size: 10 }, standoff: 8 }, tickfont: { size: 10 }, zeroline: false } }));
      $("rates-coverage").textContent = `${percent(rates.coverage)} of portfolio capital is covered by supplied duration inputs. Dollar changes use the initial target allocation. This first-order estimate is not a forecast and does not treat uncovered holdings as riskless.`;
      $("duration-results").replaceChildren(...rates.rows.map((entry) => {
        const row = el("tr");
        row.append(el("td", "", entry.symbol), el("td", "", entry.yield_type), el("td", "", numeric(entry.duration)), el("td", "", dateLabel(entry.as_of)), el("td", "", entry.source));
        return row;
      }));
    }
    renderWarnings("rates-warnings", rates?.warnings || []);
  }

  function renderWarnings(id, warnings) {
    $(id).replaceChildren(...[...new Set(warnings.filter(Boolean))].map((warning) => el("p", "", warning)));
  }

  function renderTransparency(result) {
    $("run-id").textContent = result.run_id ? `RUN ${String(result.run_id).slice(0, 10).toUpperCase()}` : "";
    renderWarnings("result-warnings", result.warnings || []);
    $("assumption-list").replaceChildren(...(result.assumptions || []).map((assumption) => el("li", "", assumption)));
    $("provenance-rows").replaceChildren(...(result.provenance || []).map((asset) => {
      const row = el("tr");
      row.append(el("td", "", asset.symbol), el("td", "", asset.source), el("td", "", dateLabel(asset.retrieved_at)), el("td", "", asset.adjustment));
      return row;
    }));
  }

  function clearAnalysisViews() {
    $("results").hidden = true;
    $("transparency-panel").hidden = true;
    $("empty-state").hidden = false;
    $("empty-state").querySelector("h2").textContent = activeTab()?.needsRun ? "Ready for the updated allocation." : "Give your portfolio a starting point.";
    $("empty-state").querySelector("p:not(.eyebrow)").textContent = activeTab()?.needsRun
      ? "The previous result has been cleared. Run analysis to calculate the portfolio currently shown in the builder."
      : "Choose a quick run for a complete example analysis, or add your own assets and set the weights, contributions, and time horizon.";
    ["main-chart", "allocation-chart", "sector-chart", "drawdown-chart", "correlation-chart", "rates-chart"].forEach((id) => {
      chartJobs.delete(id);
      if (window.Plotly && $(id).data) Plotly.purge(id);
    });
    renderRates(null);
    renderSource();
  }

  function renderResults() {
    const tab = activeTab();
    const result = tab.result;
    $("empty-state").hidden = Boolean(result);
    $("results").hidden = !result;
    $("transparency-panel").hidden = !result;
    renderSource();
    renderStatus();
    renderRates(result);
    if (!result) { clearAnalysisViews(); return; }
    renderAssetSelectors(result);
    renderMetrics(result);
    renderMainChart(result);
    renderOutcomes(result);
    renderAllocation(result);
    renderSectors(result);
    renderExposure(result);
    renderSecondaryCharts(result);
    renderTransparency(result);
  }

  function csvCell(value) {
    if (value === null || value === undefined) return "";
    let text = String(value);
    // Prevent text from becoming spreadsheet formulas when a CSV is opened.
    if (typeof value === "string" && /^[=+@\-\t\r]/.test(text)) text = `'${text}`;
    return /[",\n\r]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  }

  function exportResults() {
    const tab = activeTab();
    const result = tab.result;
    if (!result) return;
    const rows = [["Portfolio Builder analysis"], ["Portfolio", result.config.name], ["Run", result.run_id], ["Data anchor", result.as_of], ["Synthetic data", Boolean(result.synthetic)], ["Model", result.projection.model.id || result.config.model], ["Executed block length (months)", result.projection.model.block_months ?? "unavailable"], ["Random seed", result.config.seed], ["Annual risk-free override", result.config.risk_free_rate ?? "automatic historical proxy"], ["Risk-free method", result.history.risk_free?.label || riskFreeNote(result)], ["Current form differs from this exported result", isStale(tab)], [], ["section", "date", "historical_wealth_usd", "historical_contributed_usd", "historical_return_index_anchor_100", "historical_drawdown", "future_p05_usd", "future_p25_usd", "future_p50_usd", "future_p75_usd", "future_p95_usd", "future_contributed_usd"]];
    result.history.dates.forEach((date, index) => rows.push(["history", date, result.history.wealth[index], result.history.contributed[index], result.history.portfolio_index[index], result.history.drawdown[index]]));
    result.projection.dates.forEach((date, index) => rows.push(["simulation", date, "", "", "", "", ...["p05", "p25", "p50", "p75", "p95"].map((key) => result.projection.quantiles[key][index]), result.projection.contributed[index]]));
    rows.push([], ["Selected asset metrics"], ["symbol", "weight", "cumulative_return", "cagr", "annualized_volatility", "sharpe_ratio", "max_drawdown"]);
    result.config.positions.forEach((position) => {
      const metrics = result.history.asset_metrics?.[position.symbol] || {};
      rows.push([position.symbol, position.weight, ...["cumulative_return", "cagr", "annualized_volatility", "sharpe_ratio", "max_drawdown"].map((key) => metrics[key])]);
    });
    rows.push([], ["Warnings"], ...(result.warnings || []).map((warning) => [warning]), [], ["Configuration JSON", JSON.stringify(result.config)]);
    const csv = rows.map((row) => row.map(csvCell).join(",")).join("\r\n");
    const blob = new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = el("a");
    link.href = url;
    const safeName = (result.config.name || "portfolio").replace(/[^a-zA-Z0-9_-]+/g, "_").slice(0, 60);
    link.download = `${safeName}_${String(result.as_of).slice(0, 10)}.csv`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast("Exported the displayed result and its configuration.");
  }

  function exportJSON() {
    const result = activeTab().result;
    if (!result) return;
    // Preserve the input snapshot and hash alongside the model configuration.
    // This is the displayed analysis, even if the form has subsequently changed.
    const blob = new Blob([JSON.stringify(result, null, 2)], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = el("a");
    const safeName = (result.config.name || "portfolio").replace(/[^a-zA-Z0-9_-]+/g, "_").slice(0, 60);
    link.href = url;
    link.download = `${safeName}_${String(result.as_of).slice(0, 10)}.json`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast("Exported the complete result, input snapshot, and model settings.");
  }

  async function loadRateHistory() {
    if (state.rateHistoryLoading || state.bootstrap.fred_enabled === false) return;
    void loadChartLibrary().catch(() => {});
    const years = Number($("rate-history-years").value);
    state.rateHistoryLoading = true;
    $("load-rate-history").disabled = true;
    $("rate-history-years").disabled = true;
    $("rate-history-status").textContent = "Loading observed Treasury yields from FRED…";
    try {
      const payload = await api(`/api/rates/history?years=${years}`);
      state.rateHistory = payload;
      state.rateHistoryYears = years;
      state.visibleRateSeries = {
        nominal: (payload.nominal_series || ["DGS3MO", "DGS2", "DGS5", "DGS10", "DGS30"]).filter((id) => payload.series?.[id]),
        real: (payload.real_series || ["DFII10"]).filter((id) => payload.series?.[id]),
      };
      $("rate-history-status").textContent = payload.available
        ? `${years} years requested. Available observations are shown; missing series remain unavailable.`
        : "Treasury history is currently unavailable. Your portfolio settings have not changed.";
      renderRateHistory();
    } catch (error) {
      state.rateHistory = null;
      $("rate-history-chart").hidden = true;
      $("rate-series-controls").replaceChildren();
      $("rate-history-note").textContent = "";
      $("rate-history-status").textContent = error.message;
    } finally {
      state.rateHistoryLoading = false;
      $("load-rate-history").disabled = false;
      $("rate-history-years").disabled = false;
    }
  }

  function renderRateHistory() {
    const payload = state.rateHistory;
    if (!payload) return;
    const kind = state.yieldKind;
    const available = Object.values(payload.series || {})
      .filter((series) => series.yield_type === kind)
      .sort((a, b) => a.tenor_months - b.tenor_months);
    const selected = new Set(state.visibleRateSeries?.[kind] || []);
    document.querySelectorAll("[data-yield-kind]").forEach((button) => {
      const active = button.dataset.yieldKind === kind;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    $("rate-series-controls").replaceChildren(...available.map((series, index) => {
      const button = el("button", "rate-series-button");
      button.type = "button";
      button.dataset.yieldSeries = series.series_id;
      button.setAttribute("aria-pressed", String(selected.has(series.series_id)));
      const chip = el("i", "asset-option-swatch");
      chip.style.background = COLORS[index % COLORS.length];
      const tenor = series.tenor_months === 3 ? "3-month" : `${series.tenor_months / 12}-year`;
      button.append(chip, document.createTextNode(`${tenor}${kind === "real" ? " real" : ""}`));
      return button;
    }));
    const traces = available.filter((series) => selected.has(series.series_id)).map((series) => {
      const points = new Map((series.observations || []).map((observation) => [observation.date, observation.value]));
      (series.missing_dates || []).forEach((date) => { if (!points.has(date)) points.set(date, null); });
      const observations = [...points].sort(([a], [b]) => a.localeCompare(b));
      return { type: "scatter", mode: "lines", x: observations.map(([date]) => date), y: observations.map(([, value]) => value),
        name: plotText(series.name), line: { color: COLORS[available.indexOf(series) % COLORS.length], width: 1.6 }, connectgaps: false,
        hovertemplate: `${plotText(series.name)}<br>%{x|%b %d, %Y}<br>%{y:.2f}% per year<extra></extra>` };
    });
    $("rate-history-chart").hidden = !traces.length;
    if (traces.length) {
      plot("rate-history-chart", traces, baseLayout({
        margin: { l: 62, r: 24, t: 18, b: 42 }, hovermode: "x unified",
        xaxis: { type: "date", gridcolor: "#233545", tickformat: "%Y", nticks: 7, automargin: true, fixedrange: true },
        yaxis: { title: { text: "Yield · % per year", font: { size: 12 }, standoff: 10 }, tickformat: ".1f", ticksuffix: "%", gridcolor: "#233545", zeroline: true, zerolinecolor: "#627a8d", automargin: true, fixedrange: true },
      }));
    }
    $("rate-history-note").textContent = available.length
      ? `${kind === "real" ? "Real Treasury yield, shown separately from nominal rates." : "Nominal Treasury yields across maturities."} ${selected.size ? "Click series labels to show or hide them." : "Select a series above to display it."} These yields are context, not bond total returns. Source: FRED; window ${dateLabel(payload.requested_start)} to ${dateLabel(payload.requested_end)}.`
      : `No ${kind} yield series is available for this request.`;
    renderWarnings("rate-history-warnings", payload.warnings || []);
  }

  async function loadMacro() {
    $("load-macro").disabled = true;
    $("macro-results").textContent = "Loading observed rate context…";
    try {
      const payload = await api("/api/macro");
      const container = $("macro-results");
      container.replaceChildren();
      (payload.series || []).forEach((series) => {
        const item = el("div", "macro-item");
        item.append(el("span", "", series.label || series.series_id), el("strong", "", `${numeric(series.value)} ${series.units || ""}`), el("small", "", `${series.series_id} · ${dateLabel(series.date)}`));
        container.append(item);
      });
      (payload.warnings || []).forEach((warning) => container.append(el("p", "field-note", warning)));
      if (!payload.series?.length && !payload.warnings?.length) container.append(el("p", "field-note", "No observed series are available for this request. Try again later."));
    } catch (error) { $("macro-results").textContent = error.message; }
    finally { $("load-macro").disabled = false; }
  }

  function bindEvents() {
    $("portfolio-form").addEventListener("submit", runAnalysis);
    $("new-tab").addEventListener("click", createPortfolio);
    $("save-portfolio").addEventListener("click", savePortfolio);
    $("export-results").addEventListener("click", exportResults);
    $("export-json").addEventListener("click", exportJSON);
    $("methodology-button").addEventListener("click", () => $("methodology-dialog").showModal());
    $("close-methodology").addEventListener("click", () => $("methodology-dialog").close());
    $("rename-portfolio").addEventListener("click", () => { $("rename-input").value = activeTab().config.name; $("rename-dialog").showModal(); $("rename-input").select(); });
    $("rename-cancel").addEventListener("click", () => $("rename-dialog").close());
    $("rename-form").addEventListener("submit", (event) => { event.preventDefault(); const name = $("rename-input").value.trim(); if (!name) return; activeTab().config.name = name; markDirty(); $("rename-dialog").close(); });
    document.querySelectorAll("[data-quick-preset]").forEach((button) => button.addEventListener("click", () => runQuickPreset(button.dataset.quickPreset)));
    const numericFields = { "initial-capital": "initial_capital", "contribution-amount": "contribution_amount", "lookback-years": "lookback_years", "horizon-years": "horizon_years", "simulation-paths": "paths", "block-months": "block_months", "random-seed": "seed" };
    Object.entries(numericFields).forEach(([id, key]) => $(id).addEventListener("input", (event) => { activeTab().config[key] = event.target.value === "" ? null : Number(event.target.value); markDirty(); }));
    const textFields = { "contribution-frequency": "contribution_frequency", "rebalance": "rebalance", "end-month": "end_month" };
    Object.entries(textFields).forEach(([id, key]) => $(id).addEventListener("change", (event) => { activeTab().config[key] = event.target.value || null; markDirty(); }));
    $("risk-free-rate").addEventListener("input", (event) => { activeTab().config.risk_free_rate = event.target.value === "" ? null : Number(event.target.value) / 100; markDirty(); });
    $("data-mode").addEventListener("change", (event) => {
      const mode = event.target.value;
      const tab = activeTab();
      const demoSymbols = new Set(["VTI", "VXUS", "JPM", "IEF", "TIP", "AAPL", "MSFT", "GOOGL", "SPY"]);
      if (mode === "demo" && tab.config.positions.some((position) => !demoSymbols.has(position.symbol))) {
        const demo = makeTab({ ...clone(state.bootstrap.demo_config || state.bootstrap.default_config), name: "Synthetic demonstration", data_mode: "demo", end_month: null });
        state.tabs.push(demo);
        switchTab(demo.id);
        toast("Opened the synthetic demo in its own tab. Your original portfolio is preserved.");
        return;
      }
      tab.config.data_mode = mode;
      tab.config.end_month = null;
      $("end-month").value = "";
      hideSearch(); markDirty(); renderSource();
    });
    $("holdings-editor").addEventListener("toggle", () => { const tab = activeTab(); if (tab) tab.holdingsExpanded = $("holdings-editor").open; });
    $("positions").addEventListener("input", (event) => {
      const symbol = event.target.dataset.weightSymbol;
      if (!symbol) return;
      const position = activeTab().config.positions.find((item) => item.symbol === symbol);
      if (!position) return;
      position.weight = event.target.value === "" ? null : Number(event.target.value) / 100;
      markDirty();
    });
    $("positions").addEventListener("click", (event) => {
      const button = event.target.closest("[data-remove-symbol]");
      if (button) { event.preventDefault(); removeAsset(button.dataset.removeSymbol); }
    });
    $("normalize-weights")?.addEventListener("click", () => normalizeWeights());
    $("equal-weights")?.addEventListener("click", () => normalizeWeights(true));
    document.querySelectorAll("[data-choice-target]").forEach((button) => button.addEventListener("click", () => {
      const input = $(button.dataset.choiceTarget);
      if (!input) return;
      input.value = button.dataset.choiceValue;
      input.dispatchEvent(new Event(Object.hasOwn(numericFields, input.id) ? "input" : "change", { bubbles: true }));
      syncChoiceTiles();
    }));
    $("horizon-custom-years")?.addEventListener("input", (event) => {
      $("horizon-years").value = event.target.value;
      $("horizon-years").dispatchEvent(new Event("input", { bubbles: true }));
      document.querySelectorAll('[data-choice-target="horizon-years"]').forEach((button) => {
        const selected = button.dataset.choiceValue === event.target.value;
        button.classList.toggle("active", selected);
        button.setAttribute("aria-pressed", String(selected));
      });
    });
    $("asset-search").addEventListener("input", () => {
      hideSearch();
      if ($("asset-search").value.trim()) state.searchTimer = setTimeout(searchAssets, 300);
      else $("search-status").textContent = "";
    });
    $("asset-search").addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const count = $("search-results").querySelectorAll("button:not(:disabled)").length;
        selectSearchOption(state.searchIndex < 0 ? (event.key === "ArrowDown" ? 0 : count - 1) : state.searchIndex + (event.key === "ArrowDown" ? 1 : -1));
      } else if (event.key === "Enter") {
        event.preventDefault();
        const buttons = [...$("search-results").querySelectorAll("button:not(:disabled)")];
        if (state.searchIndex >= 0 && !$("search-results").hidden) buttons[state.searchIndex]?.click();
        else { clearTimeout(state.searchTimer); searchAssets(); }
      } else if (event.key === "Escape") hideSearch();
    });
    $("search-button").addEventListener("click", () => { clearTimeout(state.searchTimer); searchAssets(); });
    document.addEventListener("click", (event) => { if (!event.target.closest(".search-box, #search-results")) hideSearch(); });
    $("sector-denominator").addEventListener("change", () => { if (activeTab().result) renderSectors(activeTab().result); });
    document.querySelectorAll("[data-holdings-view]").forEach((button) => button.addEventListener("click", () => {
      const tab = activeTab();
      tab.tableView = button.dataset.holdingsView;
      tab.tableSort = "weight";
      tab.tableDirection = "desc";
      tab.tableFilter = "";
      if (tab.result) renderExposure(tab.result);
    }));
    $("holdings-filter").addEventListener("input", (event) => { const tab = activeTab(); tab.tableFilter = event.target.value; if (tab.result) renderExposure(tab.result); });
    $("holdings-sort").addEventListener("change", (event) => { const tab = activeTab(); tab.tableSort = event.target.value; tab.tableDirection = event.target.value === "symbol" ? "asc" : "desc"; if (tab.result) renderExposure(tab.result); });
    $("holdings-sort-direction").addEventListener("click", () => { const tab = activeTab(); tab.tableDirection = tab.tableDirection === "asc" ? "desc" : "asc"; if (tab.result) renderExposure(tab.result); });
    const chooseLines = (selection) => {
      const tab = activeTab();
      if (!tab.result) return;
      tab.visibleAssets = selection === "all" ? tab.result.config.positions.map((position) => position.symbol) : selection === "top" ? topSymbols(tab.result, 5) : [];
      state.chartRevision++;
      renderAssetSelectors(tab.result);
      renderMainChart(tab.result);
    };
    $("asset-lines-top").addEventListener("click", () => chooseLines("top"));
    $("asset-lines-all").addEventListener("click", () => chooseLines("all"));
    $("asset-lines-none").addEventListener("click", () => chooseLines("none"));
    $("asset-line-options").addEventListener("change", (event) => {
      const symbol = event.target.dataset.lineSymbol;
      const tab = activeTab();
      if (!symbol || !tab.result) return;
      tab.visibleAssets = event.target.checked ? [...tab.visibleAssets, symbol] : tab.visibleAssets.filter((item) => item !== symbol);
      $("asset-line-count").textContent = `${tab.visibleAssets.length} of ${tab.result.config.positions.length} shown`;
      state.chartRevision++;
      renderMainChart(tab.result);
    });
    $("correlation-options").addEventListener("change", (event) => {
      const symbol = event.target.dataset.correlationSymbol;
      const tab = activeTab();
      if (!symbol || !tab.result) return;
      if (event.target.checked && tab.correlationAssets.length >= 10) { event.target.checked = false; toast("Choose up to 10 assets for this view. All holdings remain in the analysis."); return; }
      tab.correlationAssets = event.target.checked ? [...tab.correlationAssets, symbol] : tab.correlationAssets.filter((item) => item !== symbol);
      $("correlation-count").textContent = `${tab.correlationAssets.length} of ${tab.result.config.positions.length} shown`;
      renderSecondaryCharts(tab.result);
    });
    $("correlation-top").addEventListener("click", () => { const tab = activeTab(); if (!tab.result) return; tab.correlationAssets = topSymbols(tab.result, 8); renderAssetSelectors(tab.result); renderSecondaryCharts(tab.result); });
    $("correlation-clear").addEventListener("click", () => { const tab = activeTab(); if (!tab.result) return; tab.correlationAssets = []; renderAssetSelectors(tab.result); renderSecondaryCharts(tab.result); });
    document.querySelectorAll("[data-chart-view]").forEach((button) => button.addEventListener("click", () => {
      state.chartView = button.dataset.chartView;
      state.chartRevision++;
      document.querySelectorAll("[data-chart-view]").forEach((item) => { const selected = item === button; item.classList.toggle("active", selected); item.setAttribute("aria-pressed", String(selected)); });
      if (activeTab().result) renderMainChart(activeTab().result);
    }));
    document.querySelectorAll("[data-chart-scale]").forEach((button) => button.addEventListener("click", () => {
      state.chartScale = button.dataset.chartScale;
      state.chartRevision++;
      if (activeTab().result) renderMainChart(activeTab().result);
    }));
    $("chart-reset")?.addEventListener("click", resetMainView);
    $("chart-full-range")?.addEventListener("click", () => {
      state.chartRange = state.chartRange === "full" ? "focus" : "full";
      state.chartRevision++;
      if (activeTab().result) renderMainChart(activeTab().result);
    });
    $("methodology-dialog").addEventListener("click", (event) => {
      const bounds = event.currentTarget.getBoundingClientRect();
      if (event.target === event.currentTarget && (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom)) event.currentTarget.close();
    });
    $("add-duration").addEventListener("click", () => {
      const tab = activeTab();
      const symbol = tab.config.positions.find((position) => !tab.config.duration_inputs.some((input) => input.symbol === position.symbol))?.symbol;
      if (!symbol) { toast("Each selected holding already has a duration input."); return; }
      tab.config.duration_inputs.push({ symbol, duration: null, yield_type: "nominal", as_of: "", source: "" });
      markDirty(tab); renderDurationInputs();
      document.querySelector(`#duration-${tab.config.duration_inputs.length - 1}-duration`)?.focus();
    });
    $("duration-inputs").addEventListener("input", (event) => {
      const index = event.target.dataset.durationIndex;
      const key = event.target.dataset.durationKey;
      if (index === undefined || !key) return;
      activeTab().config.duration_inputs[Number(index)][key] = key === "duration" ? (event.target.value === "" ? null : Number(event.target.value)) : event.target.value;
      markDirty();
    });
    $("duration-inputs").addEventListener("click", (event) => { const button = event.target.closest("[data-remove-duration]"); if (!button) return; activeTab().config.duration_inputs.splice(Number(button.dataset.removeDuration), 1); markDirty(); renderDurationInputs(); });
    $("load-macro").addEventListener("click", loadMacro);
    $("load-rate-history").addEventListener("click", loadRateHistory);
    $("rate-history-years").addEventListener("change", loadRateHistory);
    $("open-rate-history").addEventListener("click", () => {
      $("treasury-history-section").open = true;
      $("treasury-history-section").scrollIntoView({ behavior: "smooth", block: "start" });
      if (!state.rateHistory) loadRateHistory();
      else renderRateHistory();
    });
    $("treasury-history-section").addEventListener("toggle", () => { if ($("treasury-history-section").open && state.rateHistory) renderRateHistory(); });
    document.querySelectorAll("[data-yield-kind]").forEach((button) => button.addEventListener("click", () => {
      state.yieldKind = button.dataset.yieldKind;
      document.querySelectorAll("[data-yield-kind]").forEach((item) => { const selected = item === button; item.classList.toggle("active", selected); item.setAttribute("aria-pressed", String(selected)); });
      if (state.rateHistory) renderRateHistory();
    }));
    $("rate-series-controls").addEventListener("click", (event) => {
      const button = event.target.closest("[data-yield-series]");
      if (!button || !state.rateHistory) return;
      const id = button.dataset.yieldSeries;
      const selected = state.visibleRateSeries[state.yieldKind];
      state.visibleRateSeries[state.yieldKind] = selected.includes(id) ? selected.filter((item) => item !== id) : [...selected, id];
      renderRateHistory();
      [...$("rate-series-controls").querySelectorAll("button")].find((item) => item.dataset.yieldSeries === id)?.focus();
    });
    window.addEventListener("beforeunload", (event) => { if (state.tabs.some((tab) => tab.dirty)) { event.preventDefault(); event.returnValue = ""; } });
  }

  async function initialize() {
    try {
      const bootstrap = await api("/api/bootstrap");
      state.bootstrap = bootstrap;
      state.csrf = bootstrap.csrf_token;
      $("version-label").textContent = bootstrap.version ? `v${bootstrap.version}` : "Portfolio Builder";
      const fredEnabled = bootstrap.fred_enabled !== false;
      $("treasury-history-section").hidden = !fredEnabled;
      $("fred-notice").hidden = !fredEnabled;
      $("open-rate-history").hidden = !fredEnabled;
      $("data-mode").replaceChildren(...bootstrap.data_modes.map((mode) => { const option = el("option", "", mode.label); option.value = mode.id; return option; }));
      state.tabs = (bootstrap.portfolios || []).map((saved) => {
        const tab = makeTab({ ...clone(bootstrap.default_config), ...saved.config, name: saved.name }, saved.id, true);
        if (saved.migration_note) { tab.migrationNote = saved.migration_note; tab.savedSnapshot = null; tab.dirty = true; }
        return tab;
      });
      const fresh = !state.tabs.length;
      if (fresh) state.tabs.push(makeTab(bootstrap.default_config));
      let remembered = null;
      try { remembered = localStorage.getItem("portfolio-builder-active"); } catch (_) { /* Optional preference only. */ }
      state.active = state.tabs.some((tab) => tab.id === remembered) ? remembered : state.tabs[0].id;
      bindEvents();
      switchTab(state.active);
      $("app-shell").setAttribute("aria-busy", "false");
      // Opening the editor does not download histories; Run and the quick tiles do.
    } catch (error) {
      $("app-shell").setAttribute("aria-busy", "false");
      $("error-banner").textContent = `Could not initialize the workspace: ${error.message}`;
      $("error-banner").hidden = false;
      $("global-source").textContent = "UNAVAILABLE";
      $("run-analysis").disabled = true;
      $("save-portfolio").disabled = true;
      $("new-tab").disabled = true;
    }
  }

  initialize();
})();
