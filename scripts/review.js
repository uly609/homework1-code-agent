const $ = (id) => document.getElementById(id);
const code = $("code"),
  demo = code.value;
let turns = [];
let revision = 0,
  baseline = null,
  trend = [],
  report = null;
function element(tag, text, cls = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = cls;
  return node;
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
  $("graphPanel").hidden = true;
  $("graphBody").replaceChildren();
  const n = code.value.split("\n").length;
  $("lines").textContent = Array.from({ length: n }, (_, i) => i + 1).join(
    "\n",
  );
  $("count").textContent = n + " 行 · " + code.value.length + " 字符";
  $("mode").textContent = "等待分析";
  $("answer").textContent =
    "点击「开始分析」查看结果，选择问题可定位到对应代码行。";
  $("delta").textContent = $("gone").textContent = "";
  $("issues").replaceChildren();
  $("logs").hidden = true;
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
  let i = 0,
    a = oldLines.length,
    b = newLines.length;
  while (i < a && i < b && oldLines[i] === newLines[i]) i++;
  while (a > i && b > i && oldLines[a - 1] === newLines[b - 1]) {
    a--;
    b--;
  }
  $("diff").hidden = a === i && b === i;
  const excerpt = (lines, end) =>
    lines
      .slice(i, Math.min(end, i + 12))
      .map((line, j) => i + j + 1 + "  " + line.slice(0, 240))
      .join("\n") + (end - i > 12 ? "\n…" : "");
  $("before").textContent = "上次 −\n" + (excerpt(oldLines, a) || "（无）");
  $("after").textContent = "本次 +\n" + (excerpt(newLines, b) || "（无）");
}
function drawTrend(total) {
  trend.push(total);
  trend = trend.slice(-12);
  $("history").hidden = false;
  $("stats").textContent = "最近 " + trend.length + " 次 · 含已标记项";
  $("chart").replaceChildren();
  const max = Math.max(1, ...trend);
  for (const n of trend) {
    const col = element("span", n),
      bar = element("em", "");
    bar.style.height = (36 * n) / max + "px";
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
    $("delta").textContent =
      "新增 " +
      added +
      "　仍存在 " +
      (items.length - added) +
      "　未再检出 " +
      gone.length;
    $("gone").textContent = gone
      .slice(0, 15)
      .map((x) => "− " + x.rule_id + " · 原第 " + x.line + " 行 · " + x.scope)
      .join("\n");
    showDiff(baseline.lines, lines);
  } else $("delta").textContent = "本次已设为复查基线";
  baseline = { items, lines };
  drawTrend(items.length);
  return gone;
}
function card(item, lines) {
  const btn = element("button", "", "issue " + item.severity);
  const title = element("strong", "");
  const snippet = element(
    "code",
    (lines[item.line - 1] || "").trim().slice(0, 240),
    "snippet",
  );
  btn.append(title, snippet, item.message, element("span", item.suggestion));
  btn.onclick = () => {
    const i = Math.min(lines.length - 1, Math.max(0, item.line - 1));
    const start = lines.slice(0, i).reduce((a, b) => a + b.length + 1, 0);
    code.focus();
    code.setSelectionRange(start, start + lines[i].length);
    code.scrollTop = i * 24 - 72;
  };
  $("issues").append(btn);
  if (item.rule_id === "PY001") {
    title.textContent = "语法错误 · 第 " + item.line + " 行";
    return;
  }
  const group = element("form", "", "note"),
    input = element("input", ""),
    mark = element("button", "");
  input.maxLength = 100;
  input.required = true;
  input.placeholder = "误报原因（仅本页保留）";
  input.setAttribute("aria-label", "第 " + item.line + " 行误报原因");
  function refresh() {
    title.textContent = [
      item.status,
      item.note ? "已标误报" : item.severity === "error" ? "错误" : "警告",
      item.rule_id,
      "第 " + item.line + " 行",
      item.scope,
    ].join(" · ");
    btn.classList.toggle("muted", !!item.note);
    input.value = item.note;
    input.readOnly = !!item.note;
    mark.textContent = item.note ? "撤销标记" : "标记误报";
  }
  group.onsubmit = (e) => {
    e.preventDefault();
    item.note = item.note ? "" : input.value.trim();
    refresh();
  };
  refresh();
  group.append(input, mark);
  $("issues").append(group);
}
$("export").onclick = () => {
  if (!report) return;
  const summary = (x) => ({
    rule: x.rule_id,
    line: x.line,
    status: x.status,
    flagged: !!x.note,
  });
  const blob = new Blob(
    [
      JSON.stringify(
        {
          mode: $("mode").textContent,
          trend,
          issues: report.items.map(summary),
          noLongerDetected: report.gone.map(summary),
        },
        null,
        2,
      ),
    ],
    { type: "application/json" },
  );
  const a = element("a", "");
  a.href = URL.createObjectURL(blob);
  a.download = "CodeLens-review.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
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
  const card = computeScorecard(data.issues || []);
  $("dashboard").hidden = false;
  const kpiO = $("kpiOverall");
  kpiO.className = "kpi grade-" + card.grade;
  kpiO.querySelector("strong").textContent = card.overall.toFixed(1) + " (" + card.grade + ")";
  $("kpiSecurity").querySelector("strong").textContent = card.security;
  $("kpiReliability").querySelector("strong").textContent = card.reliability;
  $("kpiMaintain").querySelector("strong").textContent = card.maintainability;
  const steps = (data.trace || [])
    .map((t) => (t.detail && t.detail.tool ? t.detail.tool : t.event))
    .slice(0, 8)
    .join(" → ");
  $("pipeSteps").textContent = "执行链路：" + (steps || "analyze_python");
  $("pipeMeta").textContent =
    "任务 " + data.task + " · 工具调用 " + (data.tool_results || []).length + " 次 · 问题 " + (data.issues || []).length + " 项";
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
    const body = $("graphBody");
    body.replaceChildren();
    $("graphSummary").textContent =
      "AST 调用图与圈复杂度（" + (g.nodes || []).length + " 个函数 · " + (g.internal_edge_count || 0) + " 条内部调用边）";
    if (g.nodes && g.nodes.length) {
      const tbl = element("table", "", "cg-table");
      const head = document.createElement("tr");
      ["函数/方法", "行号", "行数", "圈复杂度 (CC)", "最大嵌套"].forEach((h) => head.append(element("th", h)));
      tbl.append(head);
      for (const n of g.nodes) {
        const tr = document.createElement("tr");
        [n.name, "L" + n.line, String(n.lines), String(n.complexity), String(n.max_depth)].forEach((v) =>
          tr.append(element("td", v)),
        );
        tbl.append(tr);
      }
      body.append(tbl);
    }
    const edgeLines = (g.edges || []).slice(0, 20).map((e) => (e.internal ? "[内部] " : "[外部] ") + e.caller + " -> " + e.callee + " (L" + e.line + ")");
    if (edgeLines.length) {
      body.append(element("pre", edgeLines.join("\n"), "cg-edges"));
    }
    $("graphPanel").hidden = false;
  } catch {
    /* ignore syntax error for call-graph */
  }
}

async function downloadServerExport(fmt, ext) {
  const resp = await fetch("/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      code: code.value,
      task: $("task").value,
      format: fmt,
      filename: $("file").textContent || "input.py",
    }),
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
  $("answer").textContent = "";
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
      fake_code_agent_provider: "本地结果",
      cli_missing: "未找到 Codex CLI · 本地结果",
      cli_timeout: "Codex 请求超时 · 本地结果",
      cli_failed: "Codex 调用失败，请检查登录状态 · 本地结果",
      model_http_402: "HTTP 402 · 请检查模型余额或额度 · 本地结果",
      model_http_401: "HTTP 401 · 请检查密钥 · 本地结果",
      invalid_action: "模型回复格式异常 · 本地结果",
    };
    $("mode").textContent = reason
      ? modes[reason] || "模型异常 · 本地结果"
      : data.trace.some((t) => t.detail.provider === "codex_cli")
        ? "Codex CLI + 静态分析"
        : "模型 + 静态分析";
    $("answer").textContent =
      data.degraded_mode.length && data.task === "review" && data.issues.length
        ? data.answer.split("\n")[0]
        : data.answer;
    $("follow").hidden = !!reason;
    drawLinks(data);
    $("out").scrollTop = 0;
    const lines = code.value.split("\n");
    if (data.issues.some((i) => i.rule_id === "PY001")) {
      $("delta").textContent = "语法错误，本次不更新基线和趋势。";
    } else {
      report = { items: data.issues, gone: compare(data.issues, lines) };
      $("export").disabled = false;
    }
    $("exportHtml").disabled = false;
    $("exportSarif").disabled = false;
    $("exportMd").disabled = false;
    renderDashboard(data);
    loadCallGraph(code.value, version);
    data.issues.slice(0, 100).forEach((item) => card(item, lines));
    if (data.issues.length > 100)
      $("issues").append("仅展示前 100 项，统计包含全部。");
    $("logs").hidden = false;
    $("trace").textContent = data.trace
      .map(
        (t, i) =>
          i +
          1 +
          " · " +
          t.event +
          " " +
          (t.detail.tool || t.detail.provider || t.detail.reason || ""),
      )
      .join("\n");
  } catch (e) {
    if (version === revision) {
      $("mode").textContent = "未完成";
      $("answer").textContent = e.message;
    }
  } finally {
    $("run").disabled = false;
  }
};
edit();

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
  const follow_up = {
    question,
    review: $("answer").textContent.slice(0, 4000),
    turns,
  };
  try {
    const response = await sendReview({
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        task: $("task").value,
        code: code.value,
        follow_up,
      }),
    });
    const data = await response.json();
    if (version !== revision) return;
    if (!response.ok || data.degraded_mode.length) {
      $("chatStatus").textContent = "追问未完成，请重试。原审查结果已保留。";
      return;
    }
    turns = [...turns, { question, answer: data.answer.slice(0, 3000) }].slice(
      -3,
    );
    const chat = $("dialogue");
    chat.append(
      element("p", question, "question"),
      element("p", data.answer, "reply"),
    );
    while (chat.children.length > 6) chat.firstChild.remove();
    chat.scrollTop = chat.scrollHeight;
    $("question").value = "";
    $("chatStatus").textContent =
      "最近 " +
      turns.length +
      " 轮问答 · 本次模型调用 " +
      data.trace.filter((t) => t.event === "model_replied").length +
      " 次";
  } catch {
    if (version === revision)
      $("chatStatus").textContent = "连接中断，请重试。";
  } finally {
    if (version === revision) {
      $("send").disabled = false;
      $("question").disabled = false;
    }
  }
};

let buffers = new Map(),
  selected = "";
function clearBundle() {
  buffers.clear();
  selected = "";
  $("active").hidden = true;
  $("active").replaceChildren();
  $("projectHint").textContent =
    "最多 8 个文件，仅审查选中项，其他文件提供上下文。";
}
function switchBuffer() {
  if (selected) buffers.set(selected, code.value);
  selected = $("active").value;
  code.value = buffers.get(selected);
  $("file").textContent = selected;
  reset();
}
function openBundle(entries) {
  if (
    entries.length < 2 ||
    entries.length > 8 ||
    new Set(entries.map(([name]) => name)).size !== entries.length
  )
    return alert("请选择 2–8 个文件名不同的 Python 文件。");
  if (
    entries.some(
      ([name, text]) =>
        !name.endsWith(".py") || name.length > 180 || text.length > 100000,
    ) ||
    entries.reduce((n, [, text]) => n + text.length, 0) > 200000
  )
    return alert("每个 .py 文件最多 10 万字符，合计最多 20 万字符。");
  clearBundle();
  buffers = new Map(entries);
  for (const name of buffers.keys()) $("active").append(new Option(name, name));
  $("active").hidden = false;
  $("projectHint").textContent =
    "已选 " +
    entries.length +
    " 个文件 · 在线分析会发送当前源码和相关片段。切换文件会重置复查记录。";
  switchBuffer();
}
$("active").onchange = switchBuffer;
$("bundle").onchange = async (e) => {
  const files = Array.from(e.target.files);
  e.target.value = "";
  if (!files.length) return;
  if (files.length > 8 || files.some((f) => f.size > 400000))
    return alert("请检查文件数量或大小");
  try {
    openBundle(
      await Promise.all(files.map(async (f) => [f.name, await f.text()])),
    );
  } catch {
    alert("读取文件失败，请重新选择。");
  }
};
$("projectDemo").onclick = () =>
  openBundle([
    [
      "checkout.py",
      "from pricing import discount_rate\n\n\ndef amount_due(total):\n    return total * (1 - discount_rate(total) / 100)",
    ],
    [
      "pricing.py",
      "def discount_rate(total):\n    return 0.2 if total >= 100 else 0.0",
    ],
  ]);
function sendReview(options) {
  if (!selected) return fetch("/review", options);
  const request = JSON.parse(options.body);
  const context = Object.fromEntries(
    [...buffers].filter(([name]) => name !== selected),
  );
  if (
    code.value.length +
      Object.values(context).reduce((n, s) => n + s.length, 0) >
    200000
  )
    throw Error("项目总长度超过 20 万字符。");
  return fetch("/project", {
    ...options,
    body: JSON.stringify({ active: selected, context, request }),
  });
}
function drawLinks(data) {
  if (!data.links) return;
  const box = $("links");
  box.append(
    element(
      "strong",
      "跨文件同名定义 · " + data.links.length + " 项（最多 30）",
    ),
  );
  if (data.unparsed.length)
    box.append(element("p", "未解析：" + data.unparsed.join("、")));
  for (const hit of data.links) {
    const panel = element("details", "");
    panel.append(
      element(
        "summary",
        hit.symbol +
          " · 第 " +
          hit.caller_line +
          " 行 → " +
          hit.file +
          ":" +
          hit.line,
      ),
      element("pre", hit.snippet),
    );
    box.append(panel);
  }
}
