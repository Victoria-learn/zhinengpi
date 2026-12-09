"use strict";

const $ = (selector) => document.querySelector(selector);
const icons = {
  settings: '<path d="M4 7h9m4 0h3M4 17h3m4 0h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  grid: '<rect x="3.5" y="3.5" width="6.5" height="6.5" rx="1.4"/><rect x="14" y="3.5" width="6.5" height="6.5" rx="1.4"/><rect x="3.5" y="14" width="6.5" height="6.5" rx="1.4"/><rect x="14" y="14" width="6.5" height="6.5" rx="1.4"/>',
  upload: '<path d="M12 15V3m-5 5 5-5 5 5M4 14v5a1.5 1.5 0 0 0 1.5 1.5h13A1.5 1.5 0 0 0 20 19v-5"/>',
  progress: '<path d="M6 19v-5m6 5V8m6 11V4"/>',
  book: '<path d="M3 5.5c3.4-1.1 6.4-.6 9 1.3 2.6-1.9 5.6-2.4 9-1.3V19c-3.6-.9-6.5-.4-9 1.3-2.5-1.7-5.4-2.2-9-1.3zM12 7v13"/>',
  chevron: '<path d="m9 5 7 7-7 7"/>',
  file: '<path d="M6 2.8h7.5L19 8.4v11.2A1.6 1.6 0 0 1 17.4 21H6a1.6 1.6 0 0 1-1.6-1.6v-15A1.6 1.6 0 0 1 6 2.8Z"/><path d="M13 3v6h6M8 13h7.5M8 16.5h5"/>',
  person: '<circle cx="12" cy="7" r="3.2"/><path d="M5 20v-1.6a7 7 0 0 1 14 0V20"/>',
  card: '<rect x="2.8" y="5" width="18.4" height="14" rx="2"/><circle cx="8.5" cy="10.5" r="1.4"/><path d="M5.8 15c.9-1.8 4.5-1.8 5.4 0M14 10h4m-4 4h3"/>',
  refresh: '<path d="M19.5 10A8 8 0 1 0 19 16M20 4v6h-6"/>',
  align: '<path d="M4 6h16M4 10h12M4 14h16M4 18h10"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  pen: '<path d="m14.8 4.5 4.7 4.7M4 20l5.1-1.3L20.2 7.6a2.1 2.1 0 0 0 0-3l-.8-.8a2.1 2.1 0 0 0-3 0L5.2 15Z"/>',
  bulb: '<path d="M8 15.5a6.8 6.8 0 1 1 8 0c-.8.7-1.1 1.7-1.2 2.5H9.2c-.1-.8-.4-1.8-1.2-2.5ZM10 21h4"/>',
};

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.65");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.innerHTML = icons[name];
  return svg;
}
document.querySelectorAll("[data-icon]").forEach((node) => node.replaceWith(icon(node.dataset.icon)));

function el(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

async function api(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("无法连接工作台，请确认本地服务正在运行。");
  }
  const data = await response.json();
  if (response.status === 401) location.replace("/");
  if (!response.ok) throw new Error(data.error || "请求未完成，请重试。");
  return data;
}

$("#teacher-logout").onclick = async () => {
  await api("/api/logout", {method:"POST"});
  location.replace("/");
};

function sendJson(path, method, data) {
  return api(path, {method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)});
}

let reports = [];
let reference = "";
let courseGoals = [];
let configured = false;
let remembered = false;
let apiKey = "";
let selectedId;
let currentView = "result";
let gradingId = null;
let retryAfterKey = null;
const gradeErrors = new Map();
let toastTimer;

function toast(message) {
  clearTimeout(toastTimer);
  $("#toast").textContent = message;
  $("#toast").hidden = false;
  toastTimer = setTimeout(() => { $("#toast").hidden = true; }, 3000);
}

function notice(selector, message) {
  const node = $(selector);
  node.textContent = message || "";
  node.hidden = !message;
}

function updateModelLabel() {
  const available = Boolean(configured || apiKey);
  $("#open-key").classList.toggle("configured", available);
  $("#model-label").textContent = available ? "DeepSeek · 已配置" : "配置 DeepSeek";
}

function selectReport(id) {
  selectedId = id;
  currentView = "result";
  render();
}

function renderList() {
  const list = $("#report-list");
  const completed = reports.filter(report => report.result).length;
  $("#list-count").textContent = reports.length + " 份";
  $("#progress-text").textContent = completed + " / " + reports.length;
  $("#progress").max = reports.length || 1;
  $("#progress").value = completed;
  list.replaceChildren();
  for (const report of reports) {
    const button = el("button", "report-row");
    button.type = "button";
    button.classList.toggle("selected", report.id === selectedId);
    button.setAttribute("aria-pressed", String(report.id === selectedId));
    button.title = report.title;
    const mark = el("span", "doc-icon");
    mark.append(icon("file"));
    const info = el("div");
    const detail = el("div", "row-detail");
    const state = report.id === gradingId ? "批改中" : report.result ? report.result.score + " 分" : "待批改";
    detail.append(el("span", "", report.student), el("span", "separator", "·"), el("span", report.result ? "row-score" : "pending", state));
    info.append(el("div", "row-title", report.title), detail);
    button.append(mark, info);
    button.onclick = () => selectReport(report.id);
    list.append(button);
  }
}

function subheading(name, text) {
  const h = el("h3", "subheading");
  h.append(icon(name), document.createTextNode(text));
  return h;
}

function renderResult(report) {
  const view = $("#result-view");
  view.replaceChildren();
  const result = report.result;
  if (!result || report.id === gradingId) {
    const busy = report.id === gradingId;
    const box = el("div", "waiting-state");
    box.setAttribute("role", "status");
    box.append(icon(busy ? "progress" : "pen"), el("h3", "", busy ? "正在批改报告…" : "待批改"));
    if (!busy) {
      const start = el("button", "btn primary", "开始批改");
      start.type = "button";
      start.disabled = gradingId !== null;
      start.onclick = () => startGrading(report.id);
      box.append(start);
    }
    view.append(box);
    return;
  }
  const card = el("div", "scorecard");
  const score = el("div", "score-box");
  const line = el("div", "score-line");
  line.append(el("strong", "score-value", result.score), el("span", "", "/ 100"));
  score.append(el("small", "", "报告得分"), line);
  const summary = el("div", "summary");
  summary.append(el("h3", "", "总体评语"), el("p", "", result.summary));
  card.append(score, summary);
  const head = el("div", "section-head");
  head.append(subheading("pen", "原文批注"), el("span", "origin", {teacher:"教师复核",deepseek:"DeepSeek 批改"}[result.source] || "已批改"));
  view.append(card, head);
  for (const [index, item] of result.items.entries()) {
    const row = el("div", "annotation");
    const copy = el("div");
    copy.append(el("blockquote", "", "“" + item.quote + "”"), el("p", "", item.comment));
    row.append(el("span", "annotation-index", String(index + 1).padStart(2, "0")), copy);
    view.append(row);
  }
  const note = el("div", "suggestion");
  note.append(subheading("bulb", "改进建议"), el("p", "", result.suggestion));
  view.append(note);
}

function showMarkedText(node, report) {
  const ranges = [];
  for (const item of report.result?.items || []) {
    const start = report.text.indexOf(item.quote);
    if (start >= 0 && item.quote) ranges.push({start,end:start + item.quote.length,comment:item.comment});
  }
  ranges.sort((a,b) => a.start - b.start);
  node.replaceChildren();
  let from = 0;
  for (const range of ranges) {
    if (range.start < from) continue;
    const mark = el("mark","ink-mark",report.text.slice(range.start, range.end));
    mark.title = range.comment;
    node.append(document.createTextNode(report.text.slice(from,range.start)),mark);
    from = range.end;
  }
  node.append(document.createTextNode(report.text.slice(from)));
}

function renderDocument() {
  const report = reports.find(item => item.id === selectedId);
  $("#empty-reports").hidden = Boolean(report);
  $("#report-document").hidden = !report;
  if (!report) return;
  $("#report-title").textContent = report.title;
  $("#report-student").textContent = report.student;
  $("#report-number").textContent = report.studentNo;
  $("#student-number-wrap").hidden = !report.studentNo;
  const courseLabel = [report.course, report.className].filter(Boolean).join(" · ");
  $("#report-class").textContent = courseLabel;
  $("#report-class").hidden = !courseLabel;
  showMarkedText($("#report-text"), report);
  $("#regrade").hidden = !report.result || report.id === gradingId;
  $("#regrade").disabled = gradingId !== null;
  $("#review").hidden = !report.result;
  $("#review").disabled = gradingId !== null;
  $("#download-report").hidden = !report.result;
  $("#download-report").href = "/api/reports/" + report.id + "/annotated.pdf";
  const error = gradeErrors.get(report.id);
  notice("#doc-error", error);
  if (error?.includes("API Key 无效")) {
    const retry = el("button", "retry-key", "更换 Key 并重试");
    retry.type = "button";
    retry.onclick = () => openKey(report.id);
    $("#doc-error").append(retry);
  }
  for (const name of ["result", "text"]) {
    const active = name === currentView;
    $("#" + name + "-tab").classList.toggle("active", active);
    $("#" + name + "-tab").setAttribute("aria-pressed", String(active));
    $("#" + name + "-view").hidden = !active;
  }
  renderResult(report);
}

function render() {
  renderList();
  renderDocument();
}

for (const view of ["result", "text"]) {
  $("#" + view + "-tab").onclick = () => { currentView = view; renderDocument(); };
}

async function startGrading(id) {
  if (gradingId !== null) return;
  if (!apiKey && !configured) {
    openKey(id);
    return;
  }
  gradeErrors.delete(id);
  gradingId = id;
  currentView = "result";
  render();
  try {
    const {report} = await sendJson("/api/reports/" + id + "/grade", "POST", {apiKey});
    reports[reports.findIndex(item => item.id === id)] = report;
    toast("批改完成，结果已保存");
  } catch (error) {
    gradeErrors.set(id, error.message);
    if (selectedId !== id) toast("批改未完成，请查看该报告。");
  } finally {
    gradingId = null;
    render();
  }
}
$("#regrade").onclick = () => startGrading(selectedId);

function openKey(gradeId = null) {
  retryAfterKey = gradeId;
  $("#key-input").value = apiKey;
  $("#key-input").required = !configured;
  $("#key-note").textContent = remembered ? "已使用本机保存的 Key。" : configured ? "已使用环境变量中的 Key。" : "尚未配置 Key。";
  $("#remember-key").checked = false;
  notice("#key-error");
  $("#save-key").textContent = gradeId === null ? "应用" : "应用并批改";
  $("#key-dialog").showModal();
}
$("#open-key").onclick = () => openKey();
$("#key-form").onsubmit = async (event) => {
  event.preventDefault();
  const key = $("#key-input").value.trim();
  if (!key && (!configured || $("#remember-key").checked)) { $("#key-input").focus(); return; }
  if ($("#remember-key").checked) {
    try {
      await sendJson("/api/local-key", "PUT", {apiKey:key});
      remembered = configured = true;
    } catch (error) { notice("#key-error", error.message); return; }
  }
  apiKey = key;
  $("#key-dialog").close();
  updateModelLabel();
  if (retryAfterKey !== null) startGrading(retryAfterKey);
  else toast("接口配置已应用");
};
document.querySelectorAll("[data-close]").forEach(button => {
  button.onclick = () => button.closest("dialog").close();
});

async function init() {
  try {
    const data = await api("/api/workspace");
    reports = data.reports;
    reference = data.reference;
    courseGoals = data.goals || [];
    configured = data.configured;
    remembered = data.remembered;
    updateModelLabel();
    selectedId = reports.length ? reports[0].id : null;
    render();
    $("#workspace").hidden = Boolean(location.hash && location.hash !== "#grading");
    $("#open-upload").disabled = false;
    $("#load-state").hidden = true;
    document.dispatchEvent(new Event("workspace-ready"));
  } catch (error) {
    console.error("教师工作台加载失败", error);
    $("#load-state").textContent = "工作台未能载入。请刷新页面重试。 " + error.message;
  }
}
init();
