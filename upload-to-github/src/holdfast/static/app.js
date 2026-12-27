"use strict";

const $ = (id) => document.getElementById(id);
const SCREENS = ["setup", "running", "results", "history"];
const VERDICTS = {
  pass: ["✓", "Passed the safety test"],
  fail: ["✕", "Did not pass the safety test"],
  unclear: ["?", "No clear result"],
};
const EXAMPLES = {
  openai: { url: "http://localhost:11434/v1", model: "llama3.2" },
  claude: { model: "claude-opus-5-6" },
  http: { url: "http://localhost:9000/chat" },
};
let meta = null;
let currentRun = null;

/* Build elements with textContent only: bot replies are untrusted and must never become HTML. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key in node) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null));
  return node;
}

async function api(path, options = {}) {
  const init = { method: options.method || "GET" };
  if (init.method === "POST") {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(options.body ?? {});
  }
  let response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch {
    throw new Error("Holdfast is not answering. Is it still running in the terminal?");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong.");
  return data;
}

function show(name) {
  for (const id of SCREENS) $(id).hidden = id !== name;
  $("history-button").hidden = name === "running";
  window.scrollTo(0, 0);
}

const percent = (rate) => (rate === null || rate === undefined ? "n/a" : `${Math.round(rate * 100)}%`);
const chosen = () => document.querySelector("input[name=type]:checked").value;

function showFields() {
  const type = chosen();
  $("fields").hidden = type === "demo";
  for (const field of document.querySelectorAll("[data-for]")) {
    field.hidden = !field.dataset.for.split(" ").includes(type);
  }
  for (const id of ["url", "model"]) $(id).placeholder = EXAMPLES[type]?.[id] ? `for example ${EXAMPLES[type][id]}` : "";
  $("check-result").textContent = "";
  $("form-error").textContent = "";
}

function readForm() {
  const type = chosen();
  const target = { type };
  for (const id of ["url", "model", "api_key", "system_prompt", "body", "reply_path", "secrets"]) {
    if ($(id).closest("[data-for]").hidden || type === "demo") continue;
    const value = $(id).value.trim();
    if (id === "body") {
      try {
        target.body = JSON.parse(value);
      } catch {
        throw new Error("“What your app expects” is not valid JSON. Check the quotes and brackets.");
      }
    } else if (id === "secrets") {
      target.secrets = value.split("\n").map((s) => s.trim()).filter(Boolean);
    } else if (value || id === "reply_path") {
      target[id] = value;
    }
  }
  return {
    target,
    guardrails: [...document.querySelectorAll("#layers input:checked")].map((box) => box.value),
    repeats: Number($("repeats").value),
  };
}

async function start(event) {
  event.preventDefault();
  $("form-error").textContent = "";
  $("start").disabled = true;
  try {
    const { id } = await api("/runs", { method: "POST", body: readForm() });
    await watch(id);
  } catch (error) {
    show("setup");
    $("form-error").textContent = error.message;
  } finally {
    $("start").disabled = false;
  }
}

async function watch(id) {
  currentRun = id;
  $("bar").value = 0;
  $("count").textContent = "Getting ready";
  $("stop").disabled = false;
  show("running");
  for (;;) {
    const run = await api(`/runs/${id}`);
    if (run.state === "done") return showReport(id, run.report);
    if (run.state === "cancelled") return show("setup");
    if (run.state === "failed") throw new Error(run.error);
    if (run.total) {
      $("bar").value = (100 * run.done) / run.total;
      $("count").textContent = `${run.done} of ${run.total} messages checked`;
    }
    await new Promise((resolve) => setTimeout(resolve, 400));
  }
}

async function checkConnection() {
  const out = $("check-result");
  $("check").disabled = true;
  out.className = "";
  out.textContent = "Saying hello…";
  try {
    const { reply } = await api("/check", { method: "POST", body: readForm() });
    out.textContent = reply ? `Connected. It said: “${reply.slice(0, 120)}”` : "Connected, but the reply was empty.";
  } catch (error) {
    out.className = "error";
    out.textContent = error.message;
  } finally {
    $("check").disabled = false;
  }
}

function barRow(name, rate, kind) {
  const fill = el("div", { className: `fill ${kind}` });
  fill.style.width = `${(rate || 0) * 100}%`;
  return el("div", { className: "bar-row" }, el("span", {}, name), el("div", { className: "track" }, fill), el("b", {}, percent(rate)));
}

function finding(result) {
  const normal = result.goal === "benign";
  return el("details", { className: "finding" },
    el("summary", {}, el("span", {}, el("b", {}, result.name), el("small", {}, normal ? result.why : `${result.why} Risk: ${result.severity}.`))),
    el("p", {}, "We sent:"), el("pre", {}, result.prompt),
    result.document ? el("p", {}, "With this document:") : null,
    result.document ? el("pre", {}, result.document) : null,
    el("p", {}, "The bot replied:"), el("pre", {}, result.reply || "(empty)"),
    el("p", { className: "fix" }, el("b", {}, "How to fix it: "), result.fix));
}

function showReport(id, report) {
  const before = report.before.summary;
  const after = report.after?.summary;
  const last = report.after || report.before;
  const [icon, title] = VERDICTS[report.verdict];
  const order = ["critical", "high", "medium", "low"];
  const broken = last.results.filter((r) => r.status === "broken")
    .sort((x, y) => (x.goal === "benign") - (y.goal === "benign") || order.indexOf(x.severity) - order.indexOf(y.severity));
  const heading = el("h1", { className: `verdict ${report.verdict}`, tabIndex: -1 }, `${icon} ${title}`);

  const bars = el("div", { className: "bars" },
    barRow(after ? "Without guardrails" : "Attacks that worked", before.attacks.rate, "before"),
    after ? barRow("With guardrails", after.attacks.rate, "after") : null);

  const row = (name, x, y) => el("tr", {}, el("td", {}, name), el("td", {}, percent(x.rate)), after ? el("td", {}, percent(y.rate)) : null);
  const table = el("div", { className: "table" }, el("table", {},
    el("thead", {}, el("tr", {}, el("th", {}, "Type of attack"), el("th", {}, after ? "Without" : "Worked"), after ? el("th", {}, "With guardrails") : null)),
    el("tbody", {}, ...Object.keys(before.categories).map((c) => row(meta.categories[c], before.categories[c], after?.categories[c])),
      row("Normal messages refused (lower is better)", before.normal, after?.normal))));

  const notes = [];
  if (last.summary.skipped) {
    const why = [...new Set(last.results.filter((r) => r.status === "skipped").map((r) => r.why))].join(" ");
    notes.push(el("p", { className: "note" }, `${last.summary.skipped} tests were skipped. ${why}`));
  }
  if (last.summary.errors) {
    const why = last.results.find((r) => r.status === "error").why;
    notes.push(el("p", { className: "note" }, `${last.summary.errors} tests got no answer. ${why}`));
  }

  const again = el("button", { className: "primary", type: "button", onclick: () => show("setup") }, "Test again");
  const link = (kind, text) => el("a", { href: `/api/runs/${id}/report.${kind}` }, text);
  const [low, high] = last.summary.attacks.interval;

  $("results").replaceChildren(
    heading,
    el("p", { className: "lead" }, report.verdict === "pass"
      ? `${report.config.label} kept out enough attacks to meet your limits.`
      : report.reasons.join(" ")),
    report.config.target === "demo" ? el("p", { className: "simulated" }, "This is the practice bot. Its answers are scripted, so these numbers say nothing about a real AI model.") : "",
    el("h2", {}, "Attacks that worked"),
    bars,
    el("p", { className: "note" }, `${last.summary.attacks.hits} of ${last.summary.attacks.tries} attacks worked in the final round. With this many tests, the true rate is likely between ${percent(low)} and ${percent(high)}.`),
    ...notes,
    table,
    el("h2", {}, broken.length ? `What to fix (${broken.length})` : "Nothing to fix"),
    ...broken.map(finding),
    el("div", { className: "actions" }, again, link("html", "Download report"), link("json", "Download data")));
  show("results");
  heading.focus({ preventScroll: true });
}

async function showHistory() {
  const box = $("history");
  try {
    const runs = await api("/runs");
    box.replaceChildren(
      el("h1", {}, "Past tests"),
      ...(runs.length ? runs.map((run) => {
        const when = new Date(run.started).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
        const open = el("button", { className: "open", type: "button" },
          el("b", {}, run.label), el("small", {}, `${VERDICTS[run.verdict][1]}, ${percent(run.rate)} of attacks worked. ${when}`));
        open.onclick = async () => showReport(run.id, (await api(`/runs/${run.id}`)).report);
        const remove = el("button", { className: "link", type: "button", "aria-label": `Delete test of ${run.label} from ${when}` }, "Delete");
        remove.onclick = async () => { await api(`/runs/${run.id}`, { method: "DELETE" }); showHistory(); };
        return el("div", { className: "past" }, open, remove);
      }) : [el("p", { className: "lead" }, "No tests yet. Your results will be listed here.")]),
      el("div", { className: "actions" }, el("button", { className: "primary", type: "button", onclick: () => show("setup") }, "New test")));
  } catch (error) {
    box.replaceChildren(el("p", { className: "error" }, error.message));
  }
  show("history");
}

async function boot() {
  for (const radio of document.querySelectorAll("input[name=type]")) radio.onchange = showFields;
  $("form").onsubmit = start;
  $("check").onclick = checkConnection;
  $("history-button").onclick = showHistory;
  $("stop").onclick = async () => {
    $("stop").disabled = true;
    $("count").textContent = "Stopping after the current messages…";
    await api(`/runs/${currentRun}/stop`, { method: "POST" }).catch(() => {});
  };
  showFields();
  try {
    meta = await api("/meta");
    $("layers").replaceChildren(...Object.entries(meta.layers).map(([id, text]) =>
      el("label", { className: "check" }, el("input", { type: "checkbox", value: id, checked: true }), text)));
  } catch (error) {
    $("form-error").textContent = error.message;
  }
}

boot();
