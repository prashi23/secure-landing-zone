// Renders data.json. All data goes in through textContent / setAttribute, never innerHTML.
"use strict";

const SVG_NS = "http://www.w3.org/2000/svg";
const SHORT = {
  "Amazon Elastic Compute Cloud - Compute": "EC2 compute",
  "Amazon Elastic Container Service for Kubernetes": "EKS",
  "EC2 - Other": "EC2 other",
  "AmazonCloudWatch": "CloudWatch",
  "Amazon Simple Storage Service": "S3",
  "AWS Key Management Service": "KMS",
  "Amazon Simple Queue Service": "SQS",
};
const short = (s) => SHORT[s] || s;
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const money = (n) => usd.format(n);
const signed = (n) => (n >= 0 ? "+" : "−") + usd.format(Math.abs(n));
const dayFmt = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
const day = (iso) => dayFmt.format(new Date(iso + "T00:00:00Z"));

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    node.append(typeof c === "string" ? document.createTextNode(c) : c);
  }
  return node;
}

function svg(tag, attrs) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
  return node;
}

function zText(a) {
  if (a.z_kind === "new spend") return "new spend";
  if (a.z_kind === "flat baseline") return "flat baseline";
  return String(a.z);
}

/* ---------- Header ---------- */

function renderHeader(d) {
  document.getElementById("tagline").textContent = d.tagline;
  document.getElementById("badge").textContent =
    d.data_source === "sample" ? "Demo · sample cost data" : "Live Cost Explorer data";
  const foot = document.getElementById("foot");
  foot.textContent = "";
  foot.append(
    "Built by ", el("code", { text: "console/generate.py" }),
    ` from commit ${d.commit}. Cost data: `, el("code", { text: d.costs.source_file }),
    d.data_source === "sample" ? " (synthetic)." : ".",
  );
}

/* ---------- Environments ---------- */

function renderEnvs(d) {
  const grid = document.getElementById("env-grid");
  for (const e of d.environments) {
    const a = e.apply;
    const gateClass = a.reviewer ? "gate reviewed" : a.manual ? "gate manual" : "gate";
    const main = a.manual ? "Manual apply" : "Applied on merge to main";
    const sub = [a.manual ? a.trigger : "push to main runs terragrunt apply",
      a.reviewer ? "needs a reviewer to approve (GitHub environment rule)" : null].filter(Boolean).join("; ");
    const units = e.regions.map((r) => `${r.region}: ${r.units.length} units`).join(", ");
    grid.append(el("article", { class: "card env", "aria-labelledby": `env-${e.name}` },
      el("h3", { class: "env-name", id: `env-${e.name}`, text: e.name }),
      el("div", { class: gateClass },
        el("span", { class: "gate-main", text: main }),
        el("span", { class: "gate-sub", text: sub })),
      el("dl", { class: "kv" },
        el("dt", { text: "VPC CIDR" }), el("dd", { text: e.vpc_cidr }),
        el("dt", { text: "NAT" }), el("dd", { text: e.nat === "single" ? "single gateway" : "one per AZ" }),
        el("dt", { text: "Kubernetes" }), el("dd", { text: e.kubernetes_version }),
        el("dt", { text: "Budget" }), el("dd", { text: `${money(e.monthly_budget_usd)}/month` }),
        el("dt", { text: "Account" }), el("dd", { text: e.account_id }),
        el("dt", { text: "Units" }), el("dd", { text: units })),
      el("p", { class: "env-summary", text: e.summary }),
      el("p", { class: "src", text: e.source })));
  }

  const box = document.getElementById("units");
  const deps = d.units.filter((u) => u.depends_on.length)
    .map((u) => `${u.name} depends on ${u.depends_on.join(", ")}`).join("; ");
  const waves = el("ol", { class: "waves", "aria-label": "Apply order" });
  d.unit_waves.forEach((wave, i) => {
    waves.append(el("li", { class: "wave" },
      i > 0 ? el("span", { class: "then", text: "then" }) : null,
      wave.map((u) => el("span", { class: "unit", text: u }))));
  });
  box.append(el("h3", { class: "units-h", text: "Apply order in every environment" }), waves,
    el("p", { class: "then", text: deps ? `(${deps}; units in the same step run in parallel)` : "" }));
}

/* ---------- Costs ---------- */

const W = 600, H = 44, PAD = 3;

function renderCosts(d) {
  const c = d.costs;
  const n = c.dates.length;
  const flags = new Map(); // "service|date" -> anomaly
  for (const run of c.runs) for (const a of run.anomalies) flags.set(`${a.service}|${run.date}`, { ...a, date: run.date });
  const firstChecked = c.dates.indexOf(c.first_checked_date);
  const x = (i) => (n === 1 ? W / 2 : (i / (n - 1)) * W);

  document.getElementById("costs-note").textContent =
    `The bot's detect() run once per day over ${n} days of ${d.data_source === "sample" ? "sample" : "real"} data. ` +
    `A day is flagged when it is at least ${c.z_threshold}σ above the previous ${c.lookback_days} days ` +
    `and at least ${money(c.min_delta_usd)} higher.`;
  document.getElementById("chart-cap").textContent =
    `Daily cost per service, ${day(c.dates[0])} to ${day(c.dates[n - 1])}. Each row has its own scale; ` +
    "the number on the right is that row's highest day.";

  const rows = document.getElementById("rows");
  for (const s of c.services) {
    const max = Math.max(...s.daily, 0.01);
    const y = (v) => H - PAD - (v / max) * (H - PAD * 2);
    const flagged = c.dates.map((dt, i) => [i, flags.get(`${s.name}|${dt}`)]).filter(([, a]) => a);
    const min = Math.min(...s.daily);

    let label = `${s.name}, daily cost from ${money(min)} to ${money(max)}, ${money(s.total)} total. `;
    label += flagged.length
      ? flagged.map(([, a]) => `Flagged ${day(a.date)}: ${money(a.cost)}, ${signed(a.delta)} vs normal, z ${zText(a)}.`).join(" ")
      : "No days flagged.";

    const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", role: "img", "aria-label": label });
    if (firstChecked > 0) g.append(svg("rect", { class: "svg-base", x: 0, y: 0, width: x(firstChecked) - x(0), height: H }));
    const pts = s.daily.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`);
    g.append(svg("path", { class: "svg-area", d: `M0,${H} L${pts.join(" L")} L${W},${H} Z` }));
    g.append(svg("path", { class: "svg-line draw", d: `M${pts.join(" L")}`, pathLength: 1 }));
    for (const [i] of flagged) g.append(svg("line", { class: "svg-tick", x1: x(i), x2: x(i), y1: 0, y2: H }));
    // The SVG stretches to the row width, so the round markers are HTML on top of it.
    const wrap = el("div", { class: "plot" }, g);
    for (const [i, a] of flagged) {
      const dot = el("span", { class: "dot", "aria-hidden": "true" });
      dot.style.left = `${(x(i) / W) * 100}%`;
      dot.style.top = `${(y(a.cost) / H) * 100}%`;
      wrap.append(dot);
    }
    rows.append(el("div", { class: flagged.length ? "row flagged" : "row" },
      el("div", { class: "row-name" }, short(s.name), short(s.name) !== s.name ? el("small", { text: s.name }) : null),
      wrap,
      el("div", { class: "row-max", "aria-hidden": "true", text: money(max) })));
  }

  const axis = document.getElementById("axis");
  const ticks = [...new Set([0, firstChecked, Math.round((n - 1) * 0.66), n - 1])].filter((i) => i >= 0).sort((a, b) => a - b);
  for (const i of ticks) {
    const t = el("span", { text: day(c.dates[i]) });
    t.style.left = `${(i / (n - 1)) * 100}%`;
    axis.append(t);
  }

  renderTable(c, flags, firstChecked);
  renderAnomalies(c);
}

function renderTable(c, flags, firstChecked) {
  const table = document.getElementById("cost-table");
  document.getElementById("cost-table-cap").textContent =
    `Daily cost in USD per service. Flagged days are marked "flagged". Days before ${day(c.first_checked_date)} ` +
    "are baseline only.";
  const head = el("tr", {}, el("th", { scope: "col", text: "Date" }),
    c.services.map((s) => el("th", { scope: "col", title: s.name, text: short(s.name) })));
  const body = el("tbody");
  c.dates.forEach((dt, i) => {
    const tr = el("tr", { class: i < firstChecked ? "unchecked" : false },
      el("th", { scope: "row", text: dt }));
    for (const s of c.services) {
      const a = flags.get(`${s.name}|${dt}`);
      tr.append(el("td", { class: a ? "num flag" : "num" }, s.daily[i].toFixed(2),
        a ? el("span", { text: " flagged" }) : null));
    }
    body.append(tr);
  });
  table.append(el("thead", {}, head), body);

  const btn = document.getElementById("table-toggle");
  const wrap = document.getElementById("cost-table-wrap");
  btn.addEventListener("click", () => {
    const open = btn.getAttribute("aria-expanded") !== "true";
    btn.setAttribute("aria-expanded", String(open));
    btn.textContent = open ? "Hide data table" : "Show data table";
    wrap.hidden = !open;
  });
}

function renderAnomalies(c) {
  const list = document.getElementById("anom-list");
  if (!c.runs.length) {
    list.append(el("p", { class: "empty", text: "No days crossed the threshold in this data." }));
  }
  c.runs.forEach((run, ri) => {
    for (const a of run.anomalies) {
      const id = `a${ri}-${a.service.replace(/\W+/g, "")}`;
      const card = el("article", { class: "card anom", "aria-labelledby": `${id}-h` },
        el("h4", { id: `${id}-h` }, `${short(a.service)} `, el("span", { class: "anom-date", text: day(run.date) })),
        el("dl", { class: "stats" },
          el("div", { class: "stat" }, el("dt", { text: "Change" }), el("dd", { class: "bad", text: `${signed(a.delta)}/day` })),
          el("div", { class: "stat" }, el("dt", { text: "z-score" }), el("dd", { text: zText(a) })),
          el("div", { class: "stat" }, el("dt", { text: "Increase" }),
            el("dd", { text: a.pct_increase == null ? "new" : `+${Math.round(a.pct_increase)}%` }))),
        el("p", { class: "anom-line",
          text: `${money(a.cost)} that day vs ${money(a.baseline_mean)}/day normal (σ ${money(a.baseline_std)}).` }));
      if (a === run.anomalies[0]) card.append(messageTabs(id, run));
      list.append(card);
    }
  });
  document.getElementById("fallback-note").textContent =
    `Detection is plain statistics; the model (${c.model}) only writes the message. ${c.fallback_note}`;
}

// Renders the bot's Slack mrkdwn (*bold*, `code`) the way Slack shows it. Built from text
// nodes only, so message text can never become markup.
function slackMessage(text) {
  const box = el("div", { class: "msg" });
  for (const line of text.split("\n")) {
    const p = el("p", {});
    for (const part of line.split(/(\*[^*\n]+\*|`[^`\n]+`)/)) {
      if (!part) continue;
      if (part.length > 2 && part.startsWith("*") && part.endsWith("*")) p.append(el("strong", { text: part.slice(1, -1) }));
      else if (part.length > 2 && part.startsWith("`") && part.endsWith("`")) p.append(el("code", { text: part.slice(1, -1) }));
      else p.append(document.createTextNode(part));
    }
    box.append(p);
  }
  return box;
}

function messageTabs(id, run) {
  const tabs = [
    { key: "exp", name: "Explanation", label: run.explanation.label, text: run.explanation.text, cls: "panel-label" },
    { key: "fb", name: "Fallback (API down)", label: `${run.fallback.label}: fallback_text() output`, text: run.fallback.text,
      cls: "panel-label fb" },
  ];
  const list = el("div", { class: "tabs", role: "tablist", "aria-label": `Slack message for ${day(run.date)}` });
  const panels = [];
  const buttons = tabs.map((t, i) => {
    const b = el("button", {
      type: "button", class: "tab", role: "tab", id: `${id}-t-${t.key}`, "aria-controls": `${id}-p-${t.key}`,
      "aria-selected": String(i === 0), tabindex: i === 0 ? "0" : "-1", text: t.name,
    });
    panels.push(el("div", { class: "panel", role: "tabpanel", id: `${id}-p-${t.key}`, "aria-labelledby": b.id,
      tabindex: "0", hidden: i !== 0 },
      el("p", { class: t.cls, text: t.label }),
      slackMessage(t.text)));
    return b;
  });
  const select = (i, focus) => {
    buttons.forEach((b, j) => {
      b.setAttribute("aria-selected", String(i === j));
      b.tabIndex = i === j ? 0 : -1;
      panels[j].hidden = i !== j;
    });
    if (focus) buttons[i].focus();
  };
  buttons.forEach((b, i) => {
    b.addEventListener("click", () => select(i, false));
    b.addEventListener("keydown", (ev) => {
      const last = buttons.length - 1;
      const next = { ArrowRight: i === last ? 0 : i + 1, ArrowLeft: i === 0 ? last : i - 1, Home: 0, End: last }[ev.key];
      if (next !== undefined) { ev.preventDefault(); select(next, true); }
    });
  });
  list.append(...buttons);
  return el("div", {}, list, panels);
}

/* ---------- Supply chain ---------- */

function renderSupply(d) {
  const sc = d.supply_chain;
  const ol = document.getElementById("pipeline");
  for (const p of sc.pipeline) {
    const main = p.runs_on === "main only";
    ol.append(el("li", { class: "card step" },
      el("span", { class: "step-n", "aria-hidden": "true" }),
      el("h3", { text: p.name }),
      el("code", { text: p.uses || p.run }),
      el("span", { class: main ? "when main" : "when", text: main ? "main only" : "pull requests and main" })));
  }
  document.getElementById("pipe-note").textContent = sc.push_in_build_step
    ? `On main the image is pushed in the "${sc.build_step}" step, before the scan. If the scan fails, the job ` +
      "stops before signing, so that image is never signed and the admission rule below rejects it."
    : "";

  const k = sc.kyverno;
  document.getElementById("kyverno-note").textContent =
    `Kyverno ${k.kind} ${k.policy} (${k.source}). If you fork this repo, change the owner (prashi23) to your GitHub user.`;
  const dl = document.getElementById("kyverno");
  const rows = [
    ["Mode", `${k.action}: unsigned or unverified Pods are rejected`],
    ["If verification fails to run", k.failure_policy === "Fail" ? "Pod is refused (failurePolicy: Fail)" : `failurePolicy: ${k.failure_policy}`],
    ["Applies to", `Pods in namespaces labelled ${k.namespace_label}`],
    ["Images", k.images],
    ["Trusted issuer", k.issuer],
    ["Trusted identity", k.subject],
    ["Transparency log", k.rekor],
    ["Required attestation", `${k.attestation_type}, buildType ${k.build_type}`],
    ["Digest pinning", k.mutate_digest ? "Tag rewritten to the verified digest" : "Off"],
  ];
  for (const [t, v] of rows) dl.append(el("dt", { text: t }), el("dd", { text: v }));
}

/* ---------- Guardrails ---------- */

function renderGuards(d) {
  const ul = document.getElementById("guards");
  for (const g of d.guardrails) {
    ul.append(el("li", { class: "card guard" },
      el("span", { class: "guard-mark", "aria-hidden": "true", text: "✓" }),
      el("h3", { text: g.title }),
      el("p", { text: g.detail }),
      el("div", { class: "evidence" }, el("span", { class: "src", text: g.source }), el("code", { text: g.evidence }))));
  }
}

/* ---------- Boot ---------- */

async function main() {
  const status = document.getElementById("status");
  let d;
  try {
    const res = await fetch("./data.json", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    d = await res.json();
  } catch (err) {
    status.classList.add("err");
    status.textContent = `Could not load data.json (${err.message}). Run "make console" and open http://localhost:8090/.`;
    return;
  }
  if (d.schema_version !== 1) {
    status.classList.add("err");
    status.textContent = `data.json has schema_version ${d.schema_version}; this page reads version 1. Run "make console-dist".`;
    return;
  }
  renderHeader(d);
  renderEnvs(d);
  renderCosts(d);
  renderSupply(d);
  renderGuards(d);
  status.textContent = "";
  for (const s of document.querySelectorAll("main section")) s.hidden = false;
}

main();
