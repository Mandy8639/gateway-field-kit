"use strict";

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function tableInto(id, rows) {
  const body = document.querySelector("#" + id + " tbody");
  for (const cells of rows) {
    const row = el("tr");
    for (const cell of cells) {
      if (cell && typeof cell === "object") {
        row.appendChild(el("td", cell.text, cell.cls));
      } else {
        row.appendChild(el("td", String(cell)));
      }
    }
    body.appendChild(row);
  }
}

function statusCell(status) {
  if (status === "completed") return { text: status, cls: "ok" };
  if (status === "held") return { text: status, cls: "warn" };
  return { text: status, cls: "bad" };
}

function renderCustomers(customers) {
  const root = document.getElementById("customers");
  for (const customer of customers) {
    root.appendChild(el("h3", customer.name + " (" + customer.customer_id +
      ") - total spent $" + customer.total_spent_usd));
    const table = el("table");
    const head = el("tr");
    for (const h of ["Key", "Team", "Allowed models", "Budget", "Spent",
                     "Remaining", "Rate limit", "Completed"]) {
      head.appendChild(el("th", h));
    }
    table.appendChild(head);
    for (const key of customer.keys) {
      const row = el("tr");
      row.appendChild(el("td", key.key_id));
      row.appendChild(el("td", key.team));
      row.appendChild(el("td", key.allowed_models.join(", ")));
      row.appendChild(el("td", "$" + key.budget_usd));
      row.appendChild(el("td", "$" + key.spent_usd));
      row.appendChild(el("td", "$" + key.remaining_usd));
      row.appendChild(el("td", key.rate_limit_per_minute + " / min"));
      row.appendChild(el("td", String(key.requests_completed)));
      table.appendChild(row);
    }
    root.appendChild(table);
  }
}

function renderRouting(providers, modelMap) {
  const root = document.getElementById("routing");
  const prices = {};
  for (const p of providers) {
    for (const [model, price] of Object.entries(p.models)) {
      prices[p.provider_id + "/" + model] =
        "$" + price.price_in_per_1m + " / $" + price.price_out_per_1m;
    }
  }
  const table = el("table");
  const head = el("tr");
  for (const h of ["Logical model", "Primary route", "Fallback route", "Primary price (in / out)", "Fallback price (in / out)"]) {
    head.appendChild(el("th", h));
  }
  table.appendChild(head);
  for (const [logical, targets] of Object.entries(modelMap)) {
    const row = el("tr");
    row.appendChild(el("td", logical));
    row.appendChild(el("td", targets[0].provider + " / " + targets[0].model));
    row.appendChild(el("td", targets[1].provider + " / " + targets[1].model));
    row.appendChild(el("td", prices[targets[0].provider + "/" + targets[0].model]));
    row.appendChild(el("td", prices[targets[1].provider + "/" + targets[1].model]));
    table.appendChild(row);
  }
  root.appendChild(table);
}

function renderScenario(steps) {
  const rows = steps.map((s) => {
    let detail = "";
    if (s.status === "completed" && s.failover) detail = "failover";
    if (s.status === "held") detail = "patterns: " + s.patterns.join(", ") + " (" + s.hold_id + ")";
    if (s.reason && s.status !== "held") detail = s.reason;
    return [
      s.label,
      s.key_id,
      s.model,
      statusCell(s.status),
      s.provider ? s.provider + " / " + s.provider_model : "-",
      s.cost_usd ? "$" + s.cost_usd : "-",
      detail,
    ];
  });
  tableInto("scenario-table", rows);
}

function renderLedger(entries) {
  const rows = entries.map((e) => [
    e.seq,
    e.key_id,
    e.team,
    e.logical_model,
    e.provider + " / " + e.provider_model,
    e.prompt_tokens,
    e.completion_tokens,
    "$" + e.cost_usd,
    e.failover ? { text: "yes", cls: "warn" } : "no",
  ]);
  tableInto("ledger-table", rows);
}

function renderRoutingEvents(events) {
  const root = document.getElementById("routing-events");
  const table = el("table");
  const head = el("tr");
  for (const h of ["#", "Time", "Event", "Key", "Model", "Provider", "Detail"]) {
    head.appendChild(el("th", h));
  }
  table.appendChild(head);
  for (const e of events) {
    const row = el("tr");
    row.appendChild(el("td", String(e.seq)));
    row.appendChild(el("td", e.time));
    row.appendChild(el("td", e.type,
      e.type === "failover" || e.type === "provider_down" ? "warn"
        : e.type === "provider_error" ? "bad" : "ok"));
    row.appendChild(el("td", e.key_id || "-"));
    row.appendChild(el("td", e.model || "-"));
    row.appendChild(el("td", e.provider || "-"));
    row.appendChild(el("td", e.detail));
    table.appendChild(row);
  }
  root.appendChild(table);
}

function renderGate(gateLog, holds) {
  const rows = gateLog.map((g) => [
    g.seq,
    { text: g.decision, cls: g.decision === "allow" ? "ok" : g.decision === "hold" ? "warn" : "bad" },
    g.reason,
    g.key_id || "-",
    g.model || "-",
    g.detail || "",
  ]);
  tableInto("gate-table", rows);
  const root = document.getElementById("holds");
  if (holds.length) {
    root.appendChild(el("h3", "Holds"));
    for (const h of holds) {
      root.appendChild(el("p",
        h.hold_id + ": key " + h.key_id + ", model " + h.model +
        ", patterns " + h.patterns.join(", ") + ", status " + h.status +
        (h.result_status ? ", result " + h.result_status : "")));
    }
  }
}

function renderRunbook(runbook) {
  const root = document.getElementById("runbook");
  for (const phase of runbook) {
    const box = document.createElement("div");
    box.className = "phase";
    box.appendChild(el("h3", phase.phase + " (" + phase.window + ")"));
    box.appendChild(el("p", phase.objective));
    const steps = el("ul");
    for (const step of phase.steps) steps.appendChild(el("li", step));
    box.appendChild(steps);
    box.appendChild(el("p", "Exit criteria:"));
    const exits = el("ul");
    for (const criterion of phase.exit_criteria) exits.appendChild(el("li", criterion));
    box.appendChild(exits);
    root.appendChild(box);
  }
}

function renderEval(evalData, note) {
  document.getElementById("snapshot-note").textContent = note;
  const summary = document.getElementById("eval-summary");
  const cards = [
    [evalData.passed + "/" + evalData.total, "cases passed"],
    [String(evalData.over_budget_completions), "over-budget completions"],
    [String(evalData.cross_customer_leaks), "cross-customer leaks"],
    [String(evalData.fabricated_completions), "fabricated completions"],
  ];
  for (const [category, bucket] of Object.entries(evalData.by_category)) {
    cards.push([bucket.passed + "/" + bucket.total, category]);
  }
  for (const [num, label] of cards) {
    const card = document.createElement("div");
    card.className = "card";
    card.appendChild(el("div", num, "card-num"));
    card.appendChild(el("div", label, "card-label"));
    summary.appendChild(card);
  }
  const rows = evalData.results.map((r) => [
    r.id,
    r.category,
    r.passed ? { text: "PASS", cls: "ok" } : { text: "FAIL", cls: "bad" },
  ]);
  tableInto("eval-table", rows);
}

fetch("snapshot.json")
  .then((r) => r.json())
  .then((snap) => {
    renderCustomers(snap.customers);
    renderRouting(snap.providers, snap.model_map);
    renderScenario(snap.scenario);
    renderLedger(snap.ledger);
    renderRoutingEvents(snap.routing_events);
    renderGate(snap.gate_log, snap.holds);
    renderRunbook(snap.runbook);
    renderEval(snap.eval, snap.note);
  });
