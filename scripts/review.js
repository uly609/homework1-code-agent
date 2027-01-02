const $ = (id) => document.getElementById(id);
const code = $("code");
const demo = code.value;
const fullSample = `import json
import subprocess

API_SECRET = "sk-live-hardcoded-987654"

def load_config(path):
    fh = open(path, encoding="utf-8")
    return fh.read()

def process_order(total, count, cmd):
    assert (count > 0, "count must be positive")
    if total == None:
        return 0
    raw = load_config("order.json")
    subprocess.run(cmd, shell=True)
    return total / 0
`;

let turns = [];
let revision = 0;
let baseline = null;
let trend = [];
let report = null;

function element(tag, text, cls = "") {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function switchTab(tabId) {
  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tabId);
  });
  document.querySelectorAll(".tab-pane").forEach((p) => {
    p.hidden = p.id !== tabId;
  });
}
document.querySelectorAll(".tab-btn").forEach((b) => {
  b.onclick = () => switchTab(b.dataset.tab);
});

function renderLineNumbers(issueMap = new Map()) {
  const n = code.value.split("\n").length;
  const rows = [];
  for (let i = 1; i <= n; i++) {
    const sev = issueMap.get(i);
    const mark = sev === "error" ? "● " : sev === "warning" ? "▲ " : "";
    rows.push(mark + i);
  }
  $("lines").textContent = rows.join("\n");
  $("count").textContent = n + " 行 · " + code.value.length + " 字符";
}

function reset() {
  baseline = null;
  trend = [];
  $("history").hidden = true;
  $("diff").hidden = true;
  $("before").textContent = $("after").textContent = "";
  edit();
}

function edit() {
  $("links").replaceChildren();
  revision++;
  turns = [];
  $("dialogue").replaceChildren();
  $("follow").hidden = true;
  $("question").value = "";
  $("chatStatus").textContent = "";
  $("send").disabled = false;
  $("question").disabled = false;
  report = null;
  $("export").disabled = true;
  $("exportHtml").disabled = true;
  $("exportSarif").disabled = true;
  $("exportMd").disabled = true;
  $("dashboard").hidden = true;
  $("cntIssues").textContent = "0";
  $("cntNodes").textContent = "0";
  renderLineNumbers();
  $("mode").textContent = "等待分析";
  $("answer").textContent = "点击「开始分析」查看审查结论、测试骨架或重构建议。";
  $("delta").textContent = $("gone").textContent = "";
  $("issues").replaceChildren();
  $("graphBody").innerHTML = '<p style="color:#64748b">点击「开始分析」后自动提取 AST 调用关系图与圈复杂度指标。</p>';
  $("trace").replaceChildren();
  $("diff").hidden = true;
}

code.oninput = edit;
code.onscroll = () => ($("lines").scrollTop = code.scrollTop);
$("task").onchange = edit;
$("reset").onclick = reset;

$("sample").onclick = () => {
  clearBundle();
  code.value = demo;
  $("file").textContent = "calculator.py";
  reset();
};

$("sampleFull").onclick = () => {
  clearBundle();
  code.value = fullSample;
  $("file").textContent = "audit_sample.py";
  reset();
};

$("pick").onchange = async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  e.target.value = "";
  if (f.size > 400000) return alert("文件过大，请选择 10 万字符以内的源码");
  const text = await f.text();
  clearBundle();
  code.value = text;
  $("file").textContent = f.name;
  reset();
};

function showDiff(oldLines, newLines) {
  let i = 0, a = oldLines.length, b = newLines.length;
  while (i < a && i < b && oldLines[i] === newLines[i]) i++;
  while (a > i && b > i && oldLines[a - 1] === newLines[b - 1]) { a--; b--; }
  $("diff").hidden = a === i && b === i;
  const excerpt = (lines, end) =>
    lines.slice(i, Math.min(end, i + 12)).map((line, j) => i + j + 1 + "  " + line.slice(0, 240)).join("\n") + (end - i > 12 ? "\n…" : "");
  $("before").textContent = "上次 −\n" + (excerpt(oldLines, a) || "（无）");
  $("after").textContent = "本次 +\n" + (excerpt(newLines, b) || "（无）");
}

function drawTrend(total) {
  trend.push(total);
  trend = trend.slice(-10);
  $("history").hidden = false;
  $("stats").textContent = "最近 " + trend.length + " 次分析";
  $("chart").replaceChildren();
  const max = Math.max(1, ...trend);
  for (const n of trend) {
    const col = element("span", String(n));
    const bar = element("em", "");
    bar.style.height = Math.max(4, (36 * n) / max) + "px";
    col.append(bar);
    $("chart").append(col);
  }
}

function compare(items, lines) {
  const old = new Map();
  for (const item of [...(baseline?.items || [])].reverse()) {
    if (!old.has(item.fingerprint)) old.set(item.fingerprint, []);
    old.get(item.fingerprint).push(item);
  }
  for (const item of items) {
    const match = old.get(item.fingerprint)?.pop();
    item.status = !baseline ? "首次" : match ? "仍存在" : "新增";
    item.note = match?.note || "";
  }
  const gone = [...old.values()].flat();
  if (baseline) {
    const added = items.filter((x) => x.status === "新增").length;
    $("delta").textContent = `复查对比：新增 ${added} · 仍存在 ${items.length - added} · 未再检出 ${gone.length}`;
    $("gone").textContent = gone.slice(0, 15).map((x) => `✓ 已消除 ${x.rule_id} · 原 L${x.line} · ${x.scope}`).join("\n");
    showDiff(baseline.lines, lines);
  } else {
    $("delta").textContent = "本次结果已设为复查基线";
  }
  baseline = { items, lines };
  drawTrend(items.length);
  return gone;
}

function jumpToLine(lines, lineNo) {
  const i = Math.min(lines.length - 1, Math.max(0, (lineNo || 1) - 1));
  const start = lines.slice(0, i).reduce((a, b) => a + b.length + 1, 0);
  code.focus();
  code.setSelectionRange(start, start + lines[i].length);
  code.scrollTop = Math.max(0, i * 23 - 80);
}

function card(item, lines) {
  const wrap = element("div", "", "issue-wrap " + item.severity);
  const head = element("div", "", "issue-head");
  const meta = element("div", "", "issue-meta");
  const sevLabel = item.severity === "error" ? "ERROR" : item.severity === "warning" ? "WARN" : "INFO";
  meta.append(
    element("span", sevLabel, "sev-tag " + item.severity),
    element("span", item.rule_id, "rule-tag"),
  );
  const loc = element("button", "L" + (item.line || 1) + " · " + item.scope, "loc-btn");
  loc.type = "button";
  loc.onclick = () => jumpToLine(lines, item.line);
  meta.append(loc);
  if (item.status && item.status !== "首次") {
    meta.append(element("span", item.status, "sev-tag info"));
  }
  head.append(meta);

  const body = element("div", "", "issue-body");
  body.onclick = () => jumpToLine(lines, item.line);
  const snippet = (lines[(item.line || 1) - 1] || "").trim().slice(0, 240);
  if (snippet) body.append(element("code", snippet, "snippet"));
  body.append(
    element("div", item.message, "issue-msg"),
    element("div", "建议：" + item.suggestion, "issue-sug"),
  );

  wrap.append(head, body);

  if (item.rule_id !== "PY001") {
    const toggle = element("button", "标记误报", "flag-toggle");
    toggle.type = "button";
    const form = element("form", "", "note-form");
    form.hidden = true;
    const input = element("input", "");
    input.maxLength = 100;
    input.required = true;
    input.placeholder = "输入误报原因（仅本页保留）";
    const saveBtn = element("button", "确认", "");
    saveBtn.type = "submit";
    form.append(input, saveBtn);

    function syncFlag() {
      wrap.classList.toggle("muted", !!item.note);
      toggle.textContent = item.note ? "已标误报（撤销）" : "标记误报";
      input.value = item.note || "";
      if (item.note) form.hidden = true;
    }
    toggle.onclick = () => {
      if (item.note) {
        item.note = "";
        syncFlag();
      } else {
        form.hidden = !form.hidden;
        if (!form.hidden) input.focus();
      }
    };
    form.onsubmit = (e) => {
      e.preventDefault();
      item.note = input.value.trim();
      syncFlag();
    };
    syncFlag();
    head.append(toggle);
    wrap.append(form);
  }
  $("issues").append(wrap);
}

function computeScorecard(issues) {
  const secRules = new Set(["PY004", "PY009", "PY010"]);
  const mntRules = new Set(["PY008", "PY011"]);
  const pen = { error: 25, warning: 10, info: 4 };
  let sp = 0, rp = 0, mp = 0;
  for (const i of issues) {
    const p = pen[i.severity] ?? 5;
    if (secRules.has(i.rule_id)) sp += p;
    else if (mntRules.has(i.rule_id)) mp += p;
    else rp += p;
  }
  const security = Math.max(0, 100 - sp);
  const reliability = Math.max(0, 100 - rp);
  const maintainability = Math.max(0, 100 - mp);
  const overall = Math.round((security * 0.4 + reliability * 0.4 + maintainability * 0.2) * 10) / 10;
  const grade = overall >= 90 ? "A" : overall >= 75 ? "B" : overall >= 60 ? "C" : "D";
  return { overall, grade, security, reliability, maintainability };
}

function renderDashboard(data) {
  const cardData = computeScorecard(data.issues || []);
  $("dashboard").hidden = false;
  const hasErr = (data.issues || []).some((i) => i.severity === "error");
  $("statusBanner").className = "status-banner" + (hasErr ? " has-errors" : "");

  const chain = $("pipeSteps");
  chain.replaceChildren();
  const rawSteps = (data.trace || [])
    .map((t) => (t.detail && t.detail.tool ? t.detail.tool : t.event))
    .filter((s, idx, arr) => s && arr.indexOf(s) === idx)
    .slice(0, 6);
  rawSteps.forEach((step, idx) => {
    if (idx > 0) chain.append(element("span", "→", ""));
    chain.append(element("span", "✓ " + step, "pipe-chip"));
  });
  $("pipeMeta").textContent = `任务 ${data.task} · 工具 ${data.tool_results.length} 次 · 问题 ${data.issues.length} 项`;

  $("kpiOverall").className = "kpi grade-" + cardData.grade;
  $("valOverall").textContent = cardData.overall.toFixed(1) + " (" + cardData.grade + ")";
  $("barOverall").style.width = cardData.overall + "%";

  $("kpiSecurity").className = "kpi " + (cardData.security >= 80 ? "grade-A" : cardData.security >= 60 ? "grade-C" : "grade-D");
  $("valSecurity").textContent = String(cardData.security);
  $("barSecurity").style.width = cardData.security + "%";

  $("kpiReliability").className = "kpi " + (cardData.reliability >= 80 ? "grade-A" : cardData.reliability >= 60 ? "grade-C" : "grade-D");
  $("valReliability").textContent = String(cardData.reliability);
  $("barReliability").style.width = cardData.reliability + "%";

  $("kpiMaintain").className = "kpi " + (cardData.maintainability >= 80 ? "grade-A" : "grade-C");
  $("valMaintain").textContent = String(cardData.maintainability);
  $("barMaintain").style.width = cardData.maintainability + "%";
}

function renderSvgCallGraph(graph) {
  const nodes = graph.nodes || [];
  const edges = (graph.edges || []).filter((e) => e.internal);
  if (!nodes.length) return element("p", "当前源码未定义函数或方法。", "");

  const boxW = 190, boxH = 54, gapX = 44, gapY = 24;
  const cols = Math.min(3, Math.max(1, nodes.length));
  const rows = Math.ceil(nodes.length / cols);
  const svgW = Math.max(520, cols * (boxW + gapX) + 40);
  const svgH = Math.max(110, rows * (boxH + gapY) + 40);

  const pos = new Map();
  nodes.forEach((n, idx) => {
    const col = idx % cols;
    const row = Math.floor(idx / cols);
    pos.set(n.name, { x: 20 + col * (boxW + gapX), y: 20 + row * (boxH + gapY) });
  });

  const parts = [
    `<svg viewBox="0 0 ${svgW} ${svgH}" width="100%" height="${svgH}" xmlns="http://www.w3.org/2000/svg">`,
    `<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#2563eb"/></marker></defs>`,
  ];
  for (const e of edges) {
    const a = pos.get(e.caller), b = pos.get(e.callee);
    if (!a || !b) continue;
    const x1 = a.x + boxW, y1 = a.y + boxH / 2;
    const x2 = b.x, y2 = b.y + boxH / 2;
    if (b.x > a.x) {
      parts.push(`<path d="M ${x1} ${y1} C ${x1 + 22} ${y1}, ${x2 - 22} ${y2}, ${x2} ${y2}" fill="none" stroke="#2563eb" stroke-width="2" marker-end="url(#arr)"/>`);
    } else {
      const mx = Math.min(a.x, b.x) + boxW / 2;
      parts.push(`<path d="M ${a.x + boxW / 2} ${a.y + boxH} Q ${mx} ${(a.y + b.y) / 2 + 28}, ${b.x + boxW / 2} ${b.y}" fill="none" stroke="#2563eb" stroke-width="2" marker-end="url(#arr)"/>`);
    }
  }
  for (const n of nodes) {
    const p = pos.get(n.name);
    const stroke = n.complexity >= 8 ? "#d97706" : "#2563eb";
    const fill = n.complexity >= 8 ? "#fffbeb" : "#ffffff";
    const label = n.name.length > 20 ? n.name.slice(0, 19) + "…" : n.name;
    parts.push(
      `<g>`,
      `<rect x="${p.x}" y="${p.y}" width="${boxW}" height="${boxH}" rx="10" fill="${fill}" stroke="${stroke}" stroke-width="1.6"/>`,
      `<text x="${p.x + 12}" y="${p.y + 23}" font-size="13" font-weight="700" font-family="ui-monospace,monospace" fill="#0f172a">${label.replace(/[<>&]/g, "")}</text>`,
      `<text x="${p.x + 12}" y="${p.y + 42}" font-size="11.5" font-family="system-ui,sans-serif" fill="#64748b">L${n.line} · ${n.lines}行 · CC=${n.complexity} · 嵌套=${n.max_depth}</text>`,
      `</g>`,
    );
  }
  parts.push("</svg>");
  const wrap = element("div", "", "svg-wrap");
  wrap.innerHTML = parts.join("");
  return wrap;
}

async function loadCallGraph(src, version) {
  try {
    const resp = await fetch("/call-graph", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: src }),
    });
    if (!resp.ok || version !== revision) return;
    const g = await resp.json();
    if (version !== revision) return;
    const nodes = g.nodes || [];
    $("cntNodes").textContent = String(nodes.length);
    const body = $("graphBody");
    body.replaceChildren();
    body.append(renderSvgCallGraph(g));
    if (nodes.length) {
      const tbl = element("table", "", "cg-table");
      const head = document.createElement("tr");
      ["函数/方法", "行号", "行数", "圈复杂度", "最大嵌套"].forEach((h) => head.append(element("th", h)));
      tbl.append(head);
      for (const n of nodes) {
        const tr = document.createElement("tr");
        tr.append(
          element("td", n.name),
          element("td", "L" + n.line),
          element("td", String(n.lines)),
        );
        const ccTd = document.createElement("td");
        ccTd.append(element("span", "CC " + n.complexity, "cc-pill " + (n.complexity >= 8 ? "cc-warn" : "cc-ok")));
        tr.append(ccTd, element("td", String(n.max_depth)));
        tbl.append(tr);
      }
      body.append(tbl);
    }
  } catch {
    /* ignore syntax errors */
  }
}

$("export").onclick = () => {
  if (!report) return;
  const summary = (x) => ({ rule: x.rule_id, line: x.line, status: x.status, flagged: !!x.note });
  const blob = new Blob(
    [JSON.stringify({ mode: $("mode").textContent, trend, issues: report.items.map(summary), noLongerDetected: report.gone.map(summary) }, null, 2)],
    { type: "application/json" },
  );
  const a = element("a", "");
  a.href = URL.createObjectURL(blob);
  a.download = "CodeLens-review.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};

async function downloadServerExport(fmt, ext) {
  const resp = await fetch("/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code: code.value, task: $("task").value, format: fmt, filename: $("file").textContent || "input.py" }),
  });
  if (!resp.ok) return alert("导出失败，请先确认源码有效。");
  const text = await resp.text();
  const mime = fmt === "html" ? "text/html" : fmt === "sarif" ? "application/json" : "text/markdown";
  const blob = new Blob([text], { type: mime });
  const a = element("a", "");
  a.href = URL.createObjectURL(blob);
  a.download = "CodeLens-report." + ext;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
$("exportHtml").onclick = () => downloadServerExport("html", "html");
$("exportSarif").onclick = () => downloadServerExport("sarif", "sarif");
$("exportMd").onclick = () => downloadServerExport("markdown", "md");

$("run").onclick = async () => {
  edit();
  const version = revision;
  $("run").disabled = true;
  $("mode").textContent = "分析中…";
  try {
    const r = await sendReview({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: code.value, task: $("task").value }),
    });
    const data = await r.json();
    if (version !== revision) return;
    if (!r.ok) throw Error(data.error);
    const reason = data.degraded_mode[0];
    const modes = {
      fake_code_agent_provider: "本地静态引擎",
      cli_missing: "未找到 CLI · 本地结果",
      cli_timeout: "CLI 超时 · 本地结果",
      cli_failed: "CLI 失败 · 本地结果",
      model_http_402: "HTTP 402 · 本地结果",
      model_http_401: "HTTP 401 · 本地结果",
      invalid_action: "模型格式异常 · 本地结果",
    };
    $("mode").textContent = reason
      ? modes[reason] || "模型降级 · 本地结果"
      : data.trace.some((t) => t.detail.provider === "codex_cli")
        ? "Codex CLI + AST"
        : "云端模型 + AST";
    $("answer").textContent = data.answer;
    $("follow").hidden = !!reason;
    drawLinks(data);

    const lines = code.value.split("\n");
    const sevByLine = new Map();
    for (const iss of data.issues) {
      if (!iss.line) continue;
      const prev = sevByLine.get(iss.line);
      if (iss.severity === "error" || !prev) sevByLine.set(iss.line, iss.severity);
    }
    renderLineNumbers(sevByLine);

    if (data.issues.some((i) => i.rule_id === "PY001")) {
      $("delta").textContent = "语法错误，本次不更新复查基线。";
    } else {
      report = { items: data.issues, gone: compare(data.issues, lines) };
      $("export").disabled = false;
    }
    $("exportHtml").disabled = false;
    $("exportSarif").disabled = false;
    $("exportMd").disabled = false;
    $("cntIssues").textContent = String(data.issues.length);

    if (!data.issues.length) {
      $("issues").append(element("div", "✓ 未命中任何静态规则问题。建议结合单元测试验证业务逻辑。", "delta-pill"));
    } else {
      data.issues.slice(0, 100).forEach((item) => card(item, lines));
    }

    const traceList = $("trace");
    traceList.replaceChildren();
    data.trace.forEach((t, idx) => {
      const li = element("li", "", "trace-item");
      const detail = t.detail.tool || t.detail.provider || t.detail.reason || t.detail.mode || "";
      li.append(element("span", String(idx + 1), "trace-idx"), element("span", t.event + (detail ? " · " + detail : "")));
      traceList.append(li);
    });

    renderDashboard(data);
    loadCallGraph(code.value, version);
    if ($("task").value === "testgen" || $("task").value === "explain") {
      switchTab("tabSummary");
    } else {
      switchTab("tabIssues");
    }
  } catch (e) {
    if (version === revision) {
      $("mode").textContent = "未完成";
      $("answer").textContent = e.message;
      switchTab("tabSummary");
    }
  } finally {
    $("run").disabled = false;
  }
};

for (const btn of $("prompts").children) {
  btn.onclick = () => {
    if ($("send").disabled) return;
    $("question").value = btn.textContent;
    $("question").focus();
  };
}

$("ask").onsubmit = async (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (!question || $("send").disabled || $("follow").hidden) return;
  const version = revision;
  $("send").disabled = true;
  $("question").disabled = true;
  $("chatStatus").textContent = "正在结合本次分析回答…";
  const follow_up = { question, review: $("answer").textContent.slice(0, 4000), turns };
  try {
    const response = await sendReview({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ task: $("task").value, code: code.value, follow_up }),
    });
    const data = await response.json();
    if (version !== revision) return;
    if (!response.ok || data.degraded_mode.length) {
      $("chatStatus").textContent = "追问未完成，请重试。";
      return;
    }
    turns = [...turns, { question, answer: data.answer.slice(0, 3000) }].slice(-3);
    const chat = $("dialogue");
    chat.append(element("p", question, "question"), element("p", data.answer, "reply"));
    while (chat.children.length > 6) chat.firstChild.remove();
    $("question").value = "";
    $("chatStatus").textContent = "最近 " + turns.length + " 轮问答";
  } catch {
    if (version === revision) $("chatStatus").textContent = "连接中断，请重试。";
  } finally {
    if (version === revision) {
      $("send").disabled = false;
      $("question").disabled = false;
    }
  }
};

let buffers = new Map(), selected = "";
function clearBundle() {
  buffers.clear();
  selected = "";
  $("active").hidden = true;
  $("active").replaceChildren();
  $("projectHint").textContent = "14 条统一 AST 规则 · 8 工具注册表";
}
function switchBuffer() {
  if (selected) buffers.set(selected, code.value);
  selected = $("active").value;
  code.value = buffers.get(selected);
  $("file").textContent = selected;
  reset();
}
function openBundle(entries) {
  if (entries.length < 2 || entries.length > 8 || new Set(entries.map(([n]) => n)).size !== entries.length)
    return alert("请选择 2–8 个文件名不同的 Python 文件。");
  if (entries.some(([n, t]) => !n.endsWith(".py") || n.length > 180 || t.length > 100000) || entries.reduce((n, [, t]) => n + t.length, 0) > 200000)
    return alert("每个 .py 文件最多 10 万字符，合计最多 20 万字符。");
  clearBundle();
  buffers = new Map(entries);
  for (const name of buffers.keys()) $("active").append(new Option(name, name));
  $("active").hidden = false;
  $("projectHint").textContent = `已加载 ${entries.length} 个文件 · 支持跨文件符号查证`;
  switchBuffer();
}
$("active").onchange = switchBuffer;
$("bundle").onchange = async (e) => {
  const files = Array.from(e.target.files);
  e.target.value = "";
  if (!files.length) return;
  if (files.length > 8 || files.some((f) => f.size > 400000)) return alert("请检查文件数量或大小");
  try {
    openBundle(await Promise.all(files.map(async (f) => [f.name, await f.text()])));
  } catch {
    alert("读取文件失败，请重新选择。");
  }
};
$("projectDemo").onclick = () =>
  openBundle([
    ["checkout.py", "from pricing import discount_rate\n\n\ndef amount_due(total):\n    return total * (1 - discount_rate(total) / 100)"],
    ["pricing.py", "def discount_rate(total):\n    return 0.2 if total >= 100 else 0.0"],
  ]);

function sendReview(options) {
  if (!selected) return fetch("/review", options);
  const request = JSON.parse(options.body);
  const context = Object.fromEntries([...buffers].filter(([name]) => name !== selected));
  if (code.value.length + Object.values(context).reduce((n, s) => n + s.length, 0) > 200000)
    throw Error("项目总长度超过 20 万字符。");
  return fetch("/project", { ...options, body: JSON.stringify({ active: selected, context, request }) });
}

function drawLinks(data) {
  if (!data.links) return;
  const box = $("links");
  box.append(element("strong", "跨文件同名定义 · " + data.links.length + " 项"));
  for (const hit of data.links) {
    const panel = element("details", "");
    panel.append(element("summary", `${hit.symbol} · L${hit.caller_line} → ${hit.file}:${hit.line}`), element("pre", hit.snippet));
    box.append(panel);
  }
}

edit();
