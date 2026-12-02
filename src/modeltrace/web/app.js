const PAGE_SIZE = 50;

const state = {
  tables: [],
  selectedTable: "",
  schema: null,
  records: [],
  total: 0,
  offset: 0,
  search: "",
  filters: [],
  filterLogic: "and",
  filterDraft: [],
  filterDraftLogic: "and",
  sortBy: "",
  sortOrder: "asc",
  relationships: null,
  graphRoot: null,
  graphZoom: 1,
  graphPan: { x: 0, y: 0 },
  view: "overview",
  modalMode: "create",
  editingRecord: null,
  searchTimer: null,
};

const elements = {
  tableNav: document.querySelector("#table-nav"),
  overview: document.querySelector("#overview-view"),
  graphView: document.querySelector("#graph-view"),
  tableView: document.querySelector("#tables-view"),
  tableTitle: document.querySelector("#table-title"),
  tableDescription: document.querySelector("#table-description"),
  selectedLabel: document.querySelector("#selected-table-label"),
  selectedCount: document.querySelector("#selected-table-count"),
  tableHead: document.querySelector("#table-head"),
  tableBody: document.querySelector("#table-body"),
  tableMessage: document.querySelector("#table-message"),
  tableSearch: document.querySelector("#table-search"),
  filterPanel: document.querySelector("#filter-panel"),
  filterRules: document.querySelector("#filter-rules"),
  filterError: document.querySelector("#filter-error"),
  modal: document.querySelector("#record-modal"),
  form: document.querySelector("#record-form"),
  formFields: document.querySelector("#form-fields"),
  modalTitle: document.querySelector("#modal-title"),
  modalKicker: document.querySelector("#modal-kicker"),
  modalDescription: document.querySelector("#modal-description"),
  modalError: document.querySelector("#modal-error"),
  modalSave: document.querySelector("#modal-save"),
  toastRegion: document.querySelector("#toast-region"),
};

function prettyName(value) {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const response = await fetch(path, { ...options, headers });
  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const message = typeof payload === "object" && payload?.detail ? payload.detail : `Request failed (${response.status})`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return payload;
}

function showToast(message, type = "success") {
  const toast = document.createElement("div");
  toast.className = `toast${type === "error" ? " error" : ""}`;
  toast.textContent = message;
  elements.toastRegion.append(toast);
  window.setTimeout(() => toast.remove(), 3800);
}

function setConnection(status, subtitle) {
  const dot = document.querySelector("#connection-dot");
  const statusText = document.querySelector("#connection-title");
  const apiText = document.querySelector("#api-status-text");
  const pulse = document.querySelector(".status-pulse");
  dot.className = `connection-dot ${status}`;
  pulse.className = `status-pulse ${status}`;
  statusText.textContent = status === "online" ? "Database connected" : status === "offline" ? "Database unavailable" : "Checking database";
  document.querySelector("#connection-subtitle").textContent = subtitle;
  apiText.textContent = status === "online" ? "Connected" : status === "offline" ? "Offline" : "Checking";
}

function setView(view) {
  state.view = view;
  elements.overview.classList.toggle("hidden", view !== "overview");
  elements.graphView.classList.toggle("hidden", view !== "graph");
  elements.tableView.classList.toggle("hidden", view !== "tables");
  document.querySelectorAll(".nav-item[data-view]").forEach((item) => {
    item.classList.toggle("active", item.dataset.view === view);
  });
  document.querySelector("#breadcrumb-current").textContent = view === "overview"
    ? "Overview"
    : view === "graph" ? "Relationship web" : prettyName(state.selectedTable || "tables");
  if (view === "graph" && !state.relationships) loadRelationships();
}

function setTableMessage(message, type = "") {
  elements.tableMessage.textContent = message;
  elements.tableMessage.className = `table-message${type ? ` ${type}` : ""}`;
  elements.tableMessage.classList.remove("hidden");
  elements.tableHead.innerHTML = "";
  elements.tableBody.innerHTML = "";
}

function rowKey(record) {
  if (!state.schema) return null;
  return record[state.schema.primary_key];
}

function renderTableNav() {
  if (!state.tables.length) {
    elements.tableNav.innerHTML = '<div class="nav-loading">No tables found</div>';
    return;
  }
  elements.tableNav.innerHTML = state.tables.map((table) => `
    <button class="table-nav-item${table.name === state.selectedTable ? " selected" : ""}" data-table="${escapeHtml(table.name)}">
      <span class="table-nav-glyph">▤</span><span>${escapeHtml(prettyName(table.name))}</span><span class="table-nav-count">${Number(table.count).toLocaleString()}</span>
    </button>
  `).join("");
  elements.tableNav.querySelectorAll("[data-table]").forEach((button) => {
    button.addEventListener("click", () => selectTable(button.dataset.table));
  });
}

async function loadTableCatalog() {
  try {
    const tables = await api("/admin/tables");
    state.tables = tables;
    renderTableNav();
    renderOverviewStats();
    setConnection("online", `${tables.length} tables available`);
    if (state.view === "graph") await loadRelationships();
    if (!state.selectedTable && tables.length) state.selectedTable = tables.some((item) => item.name === "training_runs") ? "training_runs" : tables[0].name;
    if (state.selectedTable) await loadRecords();
  } catch (error) {
    setConnection("offline", error.message);
    elements.tableNav.innerHTML = `<div class="nav-loading">Could not load tables</div>`;
    setTableMessage(error.message, "error");
  }
}

function graphTransform() {
  return `translate(${state.graphPan.x} ${state.graphPan.y}) scale(${state.graphZoom})`;
}

function renderRelationships(data) {
  state.relationships = data;
  const tables = data.tables || [];
  const relationships = data.relationships || [];
  document.querySelector("#graph-summary").textContent =
    `${tables.length} tables · ${relationships.length} foreign-key relationships · choose a table and record ID to view connected rows`;
  if (state.graphRoot && !tables.some((table) => table.name === state.graphRoot.table)) {
    state.graphRoot = null;
  }
  const tableSelect = document.querySelector("#graph-table");
  const previousTable = tableSelect.value;
  tableSelect.innerHTML = tables.map((table) =>
    `<option value="${escapeHtml(table.name)}">${escapeHtml(prettyName(table.name))}</option>`
  ).join("");
  const selectedTable = tables.some((table) => table.name === previousTable)
    ? previousTable
    : tables.some((table) => table.name === "training_runs") ? "training_runs" : tables[0]?.name;
  if (selectedTable) tableSelect.value = selectedTable;
  const submitButton = document.querySelector("#graph-filter button[type='submit']");
  submitButton.disabled = !tables.length;
  if (!tables.length) {
    document.querySelector("#graph-canvas").innerHTML = '<div class="graph-loading">No tables are available. Initialize the database schema first.</div>';
    return;
  }
  if (!state.graphRoot) {
    document.querySelector("#graph-canvas").innerHTML =
      '<div class="graph-loading">Choose a table and enter a record ID to display its connected records.</div>';
    document.querySelector("#graph-detail-counts").innerHTML = "";
  }
}

function renderRecordRelationships(data) {
  const nodes = data.nodes || [];
  const relationships = data.relationships || [];
  const tableNames = new Map((state.relationships?.tables || []).map((table) => [table.name, table.name]));
  const groupedNodes = new Map();
  nodes.forEach((node) => {
    if (!groupedNodes.has(node.depth)) groupedNodes.set(node.depth, []);
    groupedNodes.get(node.depth).push(node);
  });
  const width = 1120;
  const columnX = [155, 560, 965];
  const largestColumn = Math.max(1, ...[...groupedNodes.values()].map((group) => group.length));
  const height = Math.max(620, largestColumn * 100);
  const positions = new Map();
  groupedNodes.forEach((group, depth) => {
    group.forEach((node, index) => {
      positions.set(node.id, {
        x: columnX[depth] || columnX[columnX.length - 1],
        y: ((index + 1) * height) / (group.length + 1),
      });
    });
  });

  const edgeMarkup = relationships.map((edge) => {
    const from = positions.get(edge.from_id);
    const to = positions.get(edge.to_id);
    if (!from || !to) return "";
    const fromNode = nodes.find((node) => node.id === edge.from_id);
    const toNode = nodes.find((node) => node.id === edge.to_id);
    const label = `${prettyName(fromNode.table)}.${edge.from_column} → ${prettyName(toNode.table)}.${edge.to_column}`;
    const direction = Math.sign(to.x - from.x) || 1;
    return `<line class="graph-edge" x1="${from.x + direction * 84}" y1="${from.y}" x2="${to.x - direction * 91}" y2="${to.y}" marker-end="url(#relationship-arrow)"><title>${escapeHtml(label)}</title></line>`;
  }).join("");
  const nodeMarkup = nodes.map((node) => {
    const point = positions.get(node.id);
    const label = prettyName(node.table);
    const recordId = `${node.primary_key}: ${node.value}`;
    return `<g class="graph-node" data-graph-table="${escapeHtml(node.table)}" data-graph-record-id="${escapeHtml(node.value)}" role="button" tabindex="0" aria-label="Show connections from ${escapeHtml(label)} record ${escapeHtml(node.value)}">
      <rect x="${point.x - 84}" y="${point.y - 30}" width="168" height="60" rx="10"></rect>
      <text class="graph-node-title" x="${point.x}" y="${point.y - 5}" text-anchor="middle">${escapeHtml(label)}</text>
      <text class="graph-node-count" x="${point.x}" y="${point.y + 14}" text-anchor="middle">${escapeHtml(recordId)}</text>
    </g>`;
  }).join("");
  document.querySelector("#graph-canvas").innerHTML = `<svg class="relationship-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="Connected database records">
    <defs><marker id="relationship-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#aaa7d8"></path></marker></defs>
    <g id="graph-world" transform="${graphTransform()}"><g class="graph-edges">${edgeMarkup}</g><g class="graph-nodes">${nodeMarkup}</g></g>
  </svg>`;
  const counts = new Map();
  nodes.forEach((node) => counts.set(node.table, (counts.get(node.table) || 0) + 1));
  document.querySelector("#graph-detail-counts").innerHTML = [...counts]
    .map(([tableName, count]) => `<div class="graph-count-row"><span>${escapeHtml(prettyName(tableNames.get(tableName) || tableName))}</span><strong>${count}</strong></div>`)
    .join("");
  const root = nodes.find((node) => node.id === data.root_id);
  const rootLabel = root ? `${prettyName(root.table)} ${root.primary_key}=${root.value}` : "selected record";
  document.querySelector("#graph-summary").textContent =
    `${nodes.length} connected records · ${relationships.length} foreign-key links from ${rootLabel}${data.truncated ? " · graph limited to 100 records" : ""}`;
  const svg = document.querySelector(".relationship-svg");
  let drag = null;
  svg.addEventListener("pointerdown", (event) => {
    if (event.target.closest("[data-graph-table]")) return;
    drag = { x: event.clientX, y: event.clientY, panX: state.graphPan.x, panY: state.graphPan.y };
    svg.setPointerCapture(event.pointerId);
  });
  svg.addEventListener("pointermove", (event) => {
    if (!drag) return;
    const scale = svg.clientWidth / width || 1;
    state.graphPan = {
      x: drag.panX + (event.clientX - drag.x) / scale,
      y: drag.panY + (event.clientY - drag.y) / scale,
    };
    document.querySelector("#graph-world").setAttribute("transform", graphTransform());
  });
  svg.addEventListener("pointerup", () => { drag = null; });
  svg.addEventListener("pointercancel", () => { drag = null; });
  svg.addEventListener("wheel", (event) => {
    event.preventDefault();
    zoomGraph(event.deltaY < 0 ? 0.1 : -0.1);
  }, { passive: false });
  svg.querySelectorAll("[data-graph-table]").forEach((node) => {
    const graphNode = nodes.find((record) => record.table === node.dataset.graphTable
      && String(record.value) === node.dataset.graphRecordId);
    const open = () => {
      if (!graphNode) return;
      document.querySelector("#graph-table").value = graphNode.table;
      document.querySelector("#graph-record-id").value = graphNode.value;
      loadRecordRelationships(graphNode.table, String(graphNode.value));
    };
    node.addEventListener("click", open);
    node.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      }
    });
  });
}

async function loadRecordRelationships(tableName, recordId) {
  const canvas = document.querySelector("#graph-canvas");
  const errorMessage = document.querySelector("#graph-filter-error");
  const submitButton = document.querySelector("#graph-filter button[type='submit']");
  errorMessage.classList.add("hidden");
  submitButton.disabled = true;
  canvas.innerHTML = '<div class="graph-loading"><span class="spinner"></span> Loading connected records…</div>';
  try {
    const params = new URLSearchParams({ table: tableName, record_id: recordId });
    const data = await api(`/admin/relationships/records?${params}`);
    state.graphRoot = { table: tableName, recordId };
    renderRecordRelationships(data);
  } catch (error) {
    state.graphRoot = null;
    canvas.innerHTML = `<div class="graph-loading graph-error">${escapeHtml(error.message)}</div>`;
    errorMessage.textContent = error.message;
    errorMessage.classList.remove("hidden");
  } finally {
    submitButton.disabled = false;
  }
}

async function loadRelationships() {
  const canvas = document.querySelector("#graph-canvas");
  try {
    const data = await api("/admin/relationships");
    renderRelationships(data);
    if (state.graphRoot) {
      await loadRecordRelationships(state.graphRoot.table, state.graphRoot.recordId);
    }
  } catch (error) {
    state.relationships = null;
    state.graphRoot = null;
    document.querySelector("#graph-summary").textContent = "Could not load table relationships.";
    canvas.innerHTML = `<div class="graph-loading graph-error">${escapeHtml(error.message)}</div>`;
  }
}

function zoomGraph(amount) {
  state.graphZoom = Math.min(1.8, Math.max(0.55, state.graphZoom + amount));
  document.querySelector("#graph-world")?.setAttribute("transform", graphTransform());
}

async function checkHealth() {
  try {
    const response = await fetch("/health");
    const data = await response.json();
    if (response.ok && data.database === "connected") {
      setConnection("online", "API and database are ready");
    } else {
      setConnection("offline", data.database === "not_configured" ? "DATABASE_URL is not configured" : "Database is unavailable");
    }
  } catch {
    setConnection("offline", "API is unavailable");
  }
}

function renderOverviewStats() {
  const count = (name) => Number(state.tables.find((table) => table.name === name)?.count || 0);
  document.querySelector("#stat-tables").textContent = state.tables.length.toLocaleString();
  document.querySelector("#stat-runs").textContent = count("training_runs").toLocaleString();
  document.querySelector("#stat-datasets").textContent = count("datasets").toLocaleString();
  document.querySelector("#stat-models").textContent = count("models").toLocaleString();
  renderRecentRuns();
}

async function renderRecentRuns() {
  const container = document.querySelector("#recent-runs");
  if (!state.tables.some((table) => table.name === "training_runs")) {
    container.innerHTML = '<div class="empty-state compact-empty">Initialize the schema to view training runs.</div>';
    return;
  }
  try {
    const result = await api("/admin/tables/training_runs?limit=5&offset=0");
    const records = result.records;
    if (!records.length) {
      container.innerHTML = '<div class="empty-state compact-empty">No runs yet. Sync MLflow runs or create a record in the table explorer.</div>';
      return;
    }
    const idColumn = state.tables.length ? "training_run_id" : "";
    container.innerHTML = records.map((record) => {
      const status = String(record.status || "UNKNOWN").toLowerCase();
      const stateClass = status.includes("fail") ? "failed" : status.includes("run") || status.includes("pending") ? "running" : "";
      const runNo = record.run_number ?? record[idColumn] ?? "—";
      const experiment = record.experiment_id ? `Experiment ${record.experiment_id}` : "Training run";
      return `<div class="run-row">
        <div class="run-title"><span class="run-model-icon">⌁</span><span><strong>Run #${escapeHtml(runNo)}</strong><small>${escapeHtml(experiment)}</small></span></div>
        <div class="run-metric"><small>DATA VERSION</small>${escapeHtml(record.dataset_version_id ?? "—")}</div>
        <div class="run-metric"><small>STATUS</small><span class="status-badge ${stateClass}">${escapeHtml(record.status || "UNKNOWN")}</span></div>
        <button class="run-open" data-run-id="${escapeHtml(record[idColumn])}" aria-label="Open run">↗</button>
      </div>`;
    }).join("");
    container.querySelectorAll("[data-run-id]").forEach((button) => {
      button.addEventListener("click", async () => {
        await selectTable("training_runs");
        openEdit(button.dataset.runId);
      });
    });
  } catch (error) {
    container.innerHTML = `<div class="empty-state compact-empty">${escapeHtml(error.message)}</div>`;
  }
}

async function selectTable(tableName) {
  if (!state.tables.some((table) => table.name === tableName)) return;
  state.selectedTable = tableName;
  state.offset = 0;
  state.search = "";
  state.filters = [];
  state.filterDraft = [];
  state.filterLogic = "and";
  state.filterDraftLogic = "and";
  state.sortBy = "";
  state.sortOrder = "asc";
  elements.tableSearch.value = "";
  elements.filterPanel.classList.add("hidden");
  document.querySelector("#filter-toggle").setAttribute("aria-expanded", "false");
  updateFilterCount();
  renderTableNav();
  setView("tables");
  await loadRecords();
}

async function loadRecords() {
  if (!state.selectedTable) return;
  elements.tableTitle.textContent = prettyName(state.selectedTable);
  elements.tableDescription.textContent = `Browse and manage ${prettyName(state.selectedTable).toLowerCase()} records in your ModelTrace database.`;
  elements.selectedLabel.textContent = prettyName(state.selectedTable);
  elements.selectedCount.textContent = "Loading records…";
  elements.tableMessage.classList.add("hidden");
  elements.tableHead.innerHTML = "";
  elements.tableBody.innerHTML = "";
  try {
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(state.offset),
      search: state.search,
      filter_logic: state.filterLogic,
      sort_order: state.sortOrder,
    });
    if (state.filters.length) params.set("filters", JSON.stringify(state.filters));
    if (state.sortBy) params.set("sort_by", state.sortBy);
    const [schema, result] = await Promise.all([
      api(`/admin/tables/${encodeURIComponent(state.selectedTable)}/schema`),
      api(`/admin/tables/${encodeURIComponent(state.selectedTable)}?${params.toString()}`),
    ]);
    state.schema = schema;
    state.records = result.records;
    state.total = result.total;
    elements.selectedCount.textContent = `${result.total.toLocaleString()} ${result.total === 1 ? "record" : "records"}`;
    renderTable(schema, result);
  } catch (error) {
    setTableMessage(error.message, "error");
  }
}

function renderTable(schema, result) {
  const visibleColumns = schema.columns;
  elements.tableHead.innerHTML = `<tr>${visibleColumns.map((column) => {
    const direction = state.sortBy === column.name ? (state.sortOrder === "asc" ? " ↑" : " ↓") : "";
    return `<th><button class="sort-header" data-sort-column="${escapeHtml(column.name)}" aria-label="Sort by ${escapeHtml(prettyName(column.name))}">${escapeHtml(prettyName(column.name))}<span>${direction}</span></button></th>`;
  }).join("")}<th>Actions</th></tr>`;
  elements.tableHead.querySelectorAll("[data-sort-column]").forEach((button) => {
    button.addEventListener("click", async () => {
      const column = button.dataset.sortColumn;
      state.sortOrder = state.sortBy === column && state.sortOrder === "asc" ? "desc" : "asc";
      state.sortBy = column;
      state.offset = 0;
      await loadRecords();
    });
  });
  if (!result.records.length) {
    elements.tableBody.innerHTML = "";
    setTableMessage(result.total ? "No records match your search and filters." : "This table is empty. Add a record to get started.");
  } else {
    elements.tableMessage.classList.add("hidden");
    elements.tableBody.innerHTML = result.records.map((record) => `
      <tr data-record-key="${escapeHtml(rowKey(record))}">
        ${visibleColumns.map((column) => {
          const value = record[column.name];
          const formatted = value === null || value === undefined ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value);
          const cellClass = column.primary_key ? "cell-content id-cell" : "cell-content";
          return `<td title="${escapeHtml(formatted)}"><span class="${cellClass}${formatted === "—" ? " cell-muted" : ""}">${escapeHtml(formatted)}</span></td>`;
        }).join("")}
        <td><button class="edit-row-button" data-edit-key="${escapeHtml(rowKey(record))}">Edit</button></td>
      </tr>
    `).join("");
    elements.tableBody.querySelectorAll("[data-edit-key]").forEach((button) => {
      button.addEventListener("click", () => openEdit(button.dataset.editKey));
    });
  }

  const first = result.total === 0 ? 0 : result.offset + 1;
  const last = Math.min(result.offset + result.limit, result.total);
  document.querySelector("#pagination-summary").textContent = `Showing ${first.toLocaleString()}–${last.toLocaleString()} of ${result.total.toLocaleString()}`;
  document.querySelector("#page-indicator").textContent = `${Math.floor(result.offset / result.limit) + 1}`;
  document.querySelector("#prev-page").disabled = result.offset === 0;
  document.querySelector("#next-page").disabled = result.offset + result.limit >= result.total;
  document.querySelector("#create-record").disabled = !schema.columns.some((column) => !column.generated);
}

const FILTER_OPERATOR_LABELS = {
  eq: "Equals",
  ne: "Does not equal",
  contains: "Contains",
  not_contains: "Does not contain",
  starts_with: "Starts with",
  ends_with: "Ends with",
  gt: "Greater than",
  gte: "Greater than or equal",
  lt: "Less than",
  lte: "Less than or equal",
  between: "Between",
  in: "Is one of",
  not_in: "Is not one of",
  is_null: "Is empty / null",
  is_not_null: "Is not null",
  is_empty: "Is blank",
  is_not_empty: "Is not blank",
};

function filterOperators(column) {
  const kind = inputKind(column);
  const common = ["eq", "ne", "in", "not_in", "is_null", "is_not_null"];
  if (kind === "text") {
    return [...common.slice(0, 2), "contains", "not_contains", "starts_with", "ends_with", "in", "not_in", "is_null", "is_not_null", "is_empty", "is_not_empty"];
  }
  if (["integer", "number", "date", "datetime"].includes(kind)) {
    return [...common.slice(0, 2), "gt", "gte", "lt", "lte", "between", "in", "not_in", "is_null", "is_not_null"];
  }
  if (kind === "boolean") return ["eq", "ne", "is_null", "is_not_null"];
  return ["eq", "ne", "is_null", "is_not_null"];
}

function filterValueInput(column, operator, value) {
  if (["is_null", "is_not_null", "is_empty", "is_not_empty"].includes(operator)) return "";
  const kind = inputKind(column);
  const multi = operator === "in" || operator === "not_in" || operator === "between";
  if (kind === "boolean") {
    return `<select data-filter-value><option value="">Choose…</option><option value="true" ${value === "true" ? "selected" : ""}>True</option><option value="false" ${value === "false" ? "selected" : ""}>False</option></select>`;
  }
  if (kind === "json") {
    return `<input data-filter-value type="text" value="${escapeHtml(value || "")}" placeholder="JSON value">`;
  }
  const type = !multi && (kind === "integer" || kind === "number") ? "number" : !multi && kind === "date" ? "date" : !multi && kind === "datetime" ? "datetime-local" : "text";
  const step = kind === "number" ? ' step="any"' : "";
  const placeholder = multi ? (operator === "between" ? "low, high" : "Comma-separated values") : "Value";
  return `<input data-filter-value type="${type}" value="${escapeHtml(value || "")}"${step} placeholder="${placeholder}">`;
}

function renderFilterRules() {
  if (!state.schema || !state.filterDraft.length) {
    elements.filterRules.innerHTML = '<div class="filter-empty">Add a condition to narrow the results.</div>';
    return;
  }
  const columns = state.schema.columns;
  elements.filterRules.innerHTML = state.filterDraft.map((rule, index) => {
    const column = columns.find((item) => item.name === rule.column) || columns[0];
    const operators = filterOperators(column);
    const operator = operators.includes(rule.operator) ? rule.operator : operators[0];
    return `<div class="filter-rule" data-filter-index="${index}">
      <select class="filter-column" aria-label="Filter column">${columns.map((item) => `<option value="${escapeHtml(item.name)}" ${item.name === column.name ? "selected" : ""}>${escapeHtml(prettyName(item.name))}</option>`).join("")}</select>
      <select class="filter-operator" aria-label="Filter operator">${operators.map((item) => `<option value="${item}" ${item === operator ? "selected" : ""}>${FILTER_OPERATOR_LABELS[item]}</option>`).join("")}</select>
      ${filterValueInput(column, operator, rule.value)}
      <button class="remove-filter" type="button" data-remove-filter="${index}" aria-label="Remove condition">×</button>
    </div>`;
  }).join("");
  elements.filterRules.querySelectorAll(".filter-rule").forEach((row) => {
    const index = Number(row.dataset.filterIndex);
    row.querySelector(".filter-column").addEventListener("change", (event) => {
      state.filterDraft[index] = { column: event.target.value, operator: "eq", value: "" };
      renderFilterRules();
    });
    row.querySelector(".filter-operator").addEventListener("change", (event) => {
      state.filterDraft[index].operator = event.target.value;
      state.filterDraft[index].value = "";
      renderFilterRules();
    });
    row.querySelector("[data-filter-value]")?.addEventListener("input", (event) => {
      state.filterDraft[index].value = event.target.value;
    });
    row.querySelector("[data-filter-value]")?.addEventListener("change", (event) => {
      state.filterDraft[index].value = event.target.value;
    });
    row.querySelector("[data-remove-filter]").addEventListener("click", () => {
      state.filterDraft.splice(index, 1);
      renderFilterRules();
    });
  });
}

function updateFilterCount() {
  const badge = document.querySelector("#filter-count");
  badge.textContent = String(state.filters.length);
  badge.classList.toggle("hidden", state.filters.length === 0);
}

function filterValuesFromDraft() {
  const rows = [...elements.filterRules.querySelectorAll(".filter-rule")];
  return rows.map((row) => {
    const columnName = row.querySelector(".filter-column").value;
    const operator = row.querySelector(".filter-operator").value;
    const column = state.schema.columns.find((item) => item.name === columnName);
    const input = row.querySelector("[data-filter-value]");
    if (!input) return { column: columnName, operator };

    const raw = input.value.trim();
    if (!raw && !(inputKind(column) === "text" && ["eq", "ne"].includes(operator))) {
      throw new Error(`Enter a value for ${prettyName(columnName)}.`);
    }
    let values = raw;
    if (operator === "in" || operator === "not_in" || operator === "between") {
      values = raw.split(",").map((value) => value.trim());
      const expected = operator === "between" ? 2 : null;
      if (values.some((value) => value === "") || (expected && values.length !== expected)) {
        throw new Error(operator === "between" ? "Between requires exactly two comma-separated values." : "Enter comma-separated values.");
      }
    } else {
      values = [raw];
    }

    const kind = inputKind(column);
    const convert = (value) => {
      if (kind === "integer" || kind === "number") {
        const number = Number(value);
        if (!Number.isFinite(number)) throw new Error(`${prettyName(columnName)} must be numeric.`);
        return number;
      }
      if (kind === "boolean") return value === "true";
      if (kind === "json") {
        try {
          return JSON.parse(value);
        } catch {
          throw new Error(`${prettyName(columnName)} must be valid JSON.`);
        }
      }
      return value;
    };
    const converted = values.map(convert);
    return { column: columnName, operator, value: operator === "in" || operator === "not_in" || operator === "between" ? converted : converted[0] };
  });
}

function inputKind(column) {
  const type = column.type.toUpperCase();
  if (type.includes("JSON")) return "json";
  if (type.includes("BOOL")) return "boolean";
  if (type.includes("INT") || type.includes("SERIAL")) return "integer";
  if (type.includes("FLOAT") || type.includes("DOUBLE") || type.includes("REAL") || type.includes("NUMERIC") || type.includes("DECIMAL")) return "number";
  if (type.includes("TIMESTAMP") || type.includes("DATETIME")) return "datetime";
  if (type === "DATE") return "date";
  return "text";
}

function fieldInput(column, value, mode) {
  const kind = inputKind(column);
  const isLocked = column.generated || (mode === "edit" && column.primary_key);
  if (kind === "boolean") {
    const checked = value === true || value === "true";
    return `<select name="${escapeHtml(column.name)}" ${isLocked ? "disabled" : ""} ${!column.nullable && mode === "create" ? "required" : ""}>
      ${column.nullable ? `<option value="" ${value == null ? "selected" : ""}>— null —</option>` : ""}
      <option value="true" ${checked ? "selected" : ""}>True</option>
      <option value="false" ${value === false || value === "false" ? "selected" : ""}>False</option>
    </select>`;
  }
  if (kind === "json") {
    const content = value == null ? "" : JSON.stringify(value, null, 2);
    return `<textarea name="${escapeHtml(column.name)}" placeholder='{"key": "value"}' ${isLocked ? "disabled" : ""} ${!column.nullable && !column.has_default && mode === "create" ? "required" : ""}>${escapeHtml(content)}</textarea>`;
  }
  if (kind === "text" && (column.name.includes("description") || column.name.includes("missing_components") || (typeof value === "string" && value.length > 100))) {
    return `<textarea name="${escapeHtml(column.name)}" placeholder="${column.nullable ? "Optional" : "Required"}" ${isLocked ? "disabled" : ""} ${!column.nullable && !column.has_default && mode === "create" ? "required" : ""}>${escapeHtml(value ?? "")}</textarea>`;
  }
  const htmlType = kind === "integer" || kind === "number" ? "number" : kind === "datetime" ? "datetime-local" : kind === "date" ? "date" : "text";
  const step = kind === "number" ? 'step="any"' : "";
  const normalized = kind === "datetime" && typeof value === "string" ? value.replace(" ", "T").slice(0, 16) : value ?? "";
  return `<input name="${escapeHtml(column.name)}" type="${htmlType}" value="${escapeHtml(normalized)}" ${step} placeholder="${column.nullable ? "Optional" : "Required"}" ${isLocked ? "disabled" : ""} ${!column.nullable && !column.has_default && mode === "create" && !column.generated ? "required" : ""}>`;
}

function openModal(mode, record = null) {
  state.modalMode = mode;
  state.editingRecord = record;
  elements.modalTitle.textContent = mode === "create" ? "New record" : "Edit record";
  elements.modalKicker.textContent = `${prettyName(state.selectedTable).toUpperCase()} · ${mode === "create" ? "CREATE" : "UPDATE"}`;
  elements.modalDescription.textContent = mode === "create"
    ? "Fill in the record details. Database relationships and constraints are validated when you save."
    : `Editing record ${record[state.schema.primary_key]}. Primary keys and generated fields are locked.`;
  elements.modalError.classList.add("hidden");
  elements.modalSave.disabled = false;
  elements.modalSave.innerHTML = mode === "create" ? "Save record <span>→</span>" : "Save changes <span>→</span>";
  const columns = state.schema.columns.filter((column) => !(mode === "create" && column.generated));
  elements.formFields.innerHTML = columns.map((column) => {
    const value = record ? record[column.name] : null;
    const required = !column.nullable && !column.has_default && !column.generated;
    const fkHint = column.foreign_key ? `Links to ${prettyName(column.foreign_key.table)}.${column.foreign_key.column}` : column.primary_key ? "Primary key" : column.generated ? "Generated by database" : column.has_default ? "Database default applies if left blank" : column.nullable ? "Optional" : "Required";
    return `<div class="form-field">
      <div class="form-label-row"><label for="field-${escapeHtml(column.name)}">${escapeHtml(prettyName(column.name))}${required ? ' <span class="required-mark">*</span>' : ""}</label><span class="field-meta">${escapeHtml(column.type)}</span></div>
      <div>${fieldInput(column, value, mode).replace(`name="${escapeHtml(column.name)}"`, `id="field-${escapeHtml(column.name)}" name="${escapeHtml(column.name)}"`)}</div>
      <span class="field-hint">${escapeHtml(fkHint)}</span>
    </div>`;
  }).join("");
  elements.modal.classList.remove("hidden");
  document.body.style.overflow = "hidden";
  const firstInput = elements.formFields.querySelector("input:not(:disabled),textarea:not(:disabled),select:not(:disabled)");
  firstInput?.focus();
}

function openEdit(key) {
  const record = state.records.find((row) => String(row[state.schema.primary_key]) === String(key));
  if (record) openModal("edit", record);
}

function closeModal() {
  elements.modal.classList.add("hidden");
  document.body.style.overflow = "";
  elements.form.reset();
  state.editingRecord = null;
}

function formValues() {
  const values = {};
  for (const column of state.schema.columns) {
    if (state.modalMode === "create" && column.generated) continue;
    if (state.modalMode === "edit" && (column.generated || column.primary_key)) continue;
    const input = elements.form.elements.namedItem(column.name);
    if (!input || input.disabled) continue;
    const raw = input.value.trim();
    if (raw === "") {
      if (!column.nullable && !column.has_default && state.modalMode === "create") {
        throw new Error(`${prettyName(column.name)} is required.`);
      }
      if (!column.nullable && column.has_default && state.modalMode === "create") continue;
      if (state.modalMode === "edit" && !column.nullable && !column.has_default) continue;
      values[column.name] = null;
      continue;
    }
    const kind = inputKind(column);
    if (kind === "json") {
      try {
        values[column.name] = JSON.parse(raw);
      } catch {
        throw new Error(`${prettyName(column.name)} must contain valid JSON.`);
      }
    } else if (kind === "boolean") {
      values[column.name] = raw === "true";
    } else if (kind === "integer" || kind === "number") {
      const number = Number(raw);
      if (!Number.isFinite(number)) throw new Error(`${prettyName(column.name)} must be a valid number.`);
      values[column.name] = number;
    } else {
      values[column.name] = raw;
    }
  }
  return values;
}

async function saveRecord(event) {
  event.preventDefault();
  elements.modalError.classList.add("hidden");
  let values;
  try {
    values = formValues();
  } catch (error) {
    elements.modalError.textContent = error.message;
    elements.modalError.classList.remove("hidden");
    return;
  }
  elements.modalSave.disabled = true;
  elements.modalSave.textContent = "Saving…";
  try {
    if (state.modalMode === "create") {
      await api(`/admin/tables/${encodeURIComponent(state.selectedTable)}`, {
        method: "POST",
        body: JSON.stringify(values),
      });
      showToast(`${prettyName(state.selectedTable)} record created.`);
    } else {
      const key = state.editingRecord[state.schema.primary_key];
      await api(`/admin/tables/${encodeURIComponent(state.selectedTable)}/${encodeURIComponent(key)}`, {
        method: "PATCH",
        body: JSON.stringify(values),
      });
      showToast(`${prettyName(state.selectedTable)} record updated.`);
    }
    closeModal();
    await refreshAll();
  } catch (error) {
    elements.modalError.textContent = error.message;
    elements.modalError.classList.remove("hidden");
    elements.modalSave.disabled = false;
    elements.modalSave.innerHTML = state.modalMode === "create" ? "Save record <span>→</span>" : "Save changes <span>→</span>";
  }
}

async function refreshAll() {
  await checkHealth();
  state.relationships = null;
  await loadTableCatalog();
}

document.querySelectorAll(".nav-item[data-view]").forEach((button) => {
  button.addEventListener("click", () => setView(button.dataset.view));
});
document.querySelectorAll("[data-open-table]").forEach((button) => {
  button.addEventListener("click", () => selectTable(button.dataset.openTable));
});
document.querySelector("#create-record").addEventListener("click", () => {
  if (state.schema) openModal("create");
});
document.querySelector("#modal-close").addEventListener("click", closeModal);
document.querySelector("#modal-cancel").addEventListener("click", closeModal);
elements.modal.addEventListener("click", (event) => {
  if (event.target === elements.modal) closeModal();
});
elements.form.addEventListener("submit", saveRecord);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !elements.modal.classList.contains("hidden")) closeModal();
});
document.querySelector("#prev-page").addEventListener("click", async () => {
  state.offset = Math.max(0, state.offset - PAGE_SIZE);
  await loadRecords();
});
document.querySelector("#next-page").addEventListener("click", async () => {
  if (state.offset + PAGE_SIZE < state.total) state.offset += PAGE_SIZE;
  await loadRecords();
});
elements.tableSearch.addEventListener("input", () => {
  window.clearTimeout(state.searchTimer);
  state.searchTimer = window.setTimeout(async () => {
    state.search = elements.tableSearch.value.trim();
    state.offset = 0;
    await loadRecords();
  }, 250);
});
document.querySelector("#filter-toggle").addEventListener("click", () => {
  const opening = elements.filterPanel.classList.contains("hidden");
  if (opening) {
    state.filterDraft = state.filters.map((rule) => ({
      ...rule,
      value: Array.isArray(rule.value) ? rule.value.join(", ") : rule.value && typeof rule.value === "object" ? JSON.stringify(rule.value) : rule.value == null ? "" : String(rule.value),
    }));
    state.filterDraftLogic = state.filterLogic;
    document.querySelector("#filter-logic").value = state.filterDraftLogic;
    renderFilterRules();
  }
  elements.filterPanel.classList.toggle("hidden", !opening);
  document.querySelector("#filter-toggle").setAttribute("aria-expanded", String(opening));
});
document.querySelector("#filter-logic").addEventListener("change", (event) => {
  state.filterDraftLogic = event.target.value;
});
document.querySelector("#add-filter").addEventListener("click", () => {
  if (!state.schema || state.filterDraft.length >= 20) return;
  state.filterDraft.push({ column: state.schema.columns[0].name, operator: "eq", value: "" });
  renderFilterRules();
});
document.querySelector("#clear-filters").addEventListener("click", async () => {
  state.filters = [];
  state.filterDraft = [];
  state.filterLogic = "and";
  state.filterDraftLogic = "and";
  state.offset = 0;
  document.querySelector("#filter-logic").value = "and";
  elements.filterError.classList.add("hidden");
  renderFilterRules();
  updateFilterCount();
  await loadRecords();
});
document.querySelector("#apply-filters").addEventListener("click", async () => {
  elements.filterError.classList.add("hidden");
  try {
    state.filters = filterValuesFromDraft();
    state.filterLogic = state.filterDraftLogic;
    state.offset = 0;
    updateFilterCount();
    await loadRecords();
  } catch (error) {
    elements.filterError.textContent = error.message;
    elements.filterError.classList.remove("hidden");
  }
});
document.querySelector("#graph-filter").addEventListener("submit", async (event) => {
  event.preventDefault();
  const tableName = document.querySelector("#graph-table").value;
  const recordId = document.querySelector("#graph-record-id").value.trim();
  if (tableName && recordId) await loadRecordRelationships(tableName, recordId);
});
document.querySelector("#graph-refresh").addEventListener("click", loadRelationships);
document.querySelector("#graph-zoom-in").addEventListener("click", () => zoomGraph(0.15));
document.querySelector("#graph-zoom-out").addEventListener("click", () => zoomGraph(-0.15));
document.querySelector("#graph-fit").addEventListener("click", () => {
  state.graphZoom = 1;
  state.graphPan = { x: 0, y: 0 };
  document.querySelector("#graph-world")?.setAttribute("transform", graphTransform());
});
document.querySelector("#table-refresh").addEventListener("click", refreshAll);
document.querySelector("#top-refresh").addEventListener("click", refreshAll);
document.querySelector("#refresh-sidebar").addEventListener("click", refreshAll);
document.querySelector("#connection-refresh").addEventListener("click", checkHealth);
document.querySelector("#note-dismiss").addEventListener("click", (event) => event.currentTarget.closest(".overview-note").remove());

checkHealth();
loadTableCatalog();
