(() => {
  "use strict";

  let book;
  let tab = "grades";
  const root = () => document.getElementById("analytics-page");
  const display = value => value == null ? "—" : String(value);

  function button(label, className, action) {
    const node = el("button", className, label);
    node.type = "button";
    node.onclick = action;
    return node;
  }

  function metric(label, value) {
    const node = el("article", "analysis-metric");
    node.append(el("span", "", label), el("strong", "", display(value)));
    return node;
  }

  async function download(format, trigger) {
    trigger.disabled = true;
    try {
      const response = await fetch("/api/analytics/export." + format);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.error || "文件导出失败，请重试。");
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = (book.className ? book.className + "－" : "") + "成绩与失分分析." + format;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (error) {
      toast(error.message);
    } finally {
      trigger.disabled = false;
    }
  }

  function editUsual(person) {
    const dialog = el("dialog", "analysis-edit-dialog");
    const form = el("form");
    const header = el("header", "dialog-head");
    header.append(el("h2", "", "编辑平时分"), button("关闭", "text-btn", () => dialog.close()));
    const body = el("div", "form-body");
    body.append(el("p", "form-note", person.name + " · " + person.studentNo));
    const label = el("label", "", "平时分（0–100）");
    const input = el("input");
    input.type = "number";
    input.min = "0";
    input.max = "100";
    input.step = "0.1";
    input.placeholder = "留空表示尚未录入";
    input.value = person.usual == null ? "" : person.usual;
    label.append(input);
    const errorLine = el("p", "notice");
    errorLine.hidden = true;
    errorLine.setAttribute("role", "alert");
    body.append(label, errorLine);
    const foot = el("footer", "dialog-foot");
    const save = el("button", "btn primary", "保存分数");
    save.type = "submit";
    foot.append(button("取消", "btn plain", () => dialog.close()), save);
    form.append(header, body, foot);
    form.onsubmit = async event => {
      event.preventDefault();
      save.disabled = true;
      try {
        book = await sendJson("/api/analytics/usual", "PUT", {
          key: person.key, score: input.value === "" ? null : Number(input.value),
        });
        dialog.close();
        render();
        toast("平时分已保存");
      } catch (error) {
        errorLine.textContent = error.message;
        errorLine.hidden = false;
      } finally {
        save.disabled = false;
      }
    };
    dialog.append(form);
    dialog.addEventListener("close", () => dialog.remove(), {once: true});
    document.body.append(dialog);
    dialog.showModal();
    input.focus();
  }

  function gradeTable() {
    const part = el("div", "analysis-content");
    const wrapper = el("div", "analysis-table-scroll");
    const table = el("table", "analysis-table");
    table.setAttribute("aria-label", "班级成绩登记表");
    const headers = table.createTHead().insertRow();
    for (const name of ["排名", "学生 / 学号", "最近提交的报告", "报告分（70%）", "平时分（30%）", "综合分"]) {
      const th = el("th", "", name);
      th.scope = "col";
      headers.append(th);
    }
    const body = table.createTBody();
    if (!book.rows.length) {
      const empty = body.insertRow().insertCell();
      empty.colSpan = 6;
      empty.textContent = "录入班级名单后可登记成绩。";
    }
    for (const person of book.rows) {
      const row = body.insertRow();
      row.insertCell().textContent = display(person.rank);
      const studentCell = row.insertCell();
      studentCell.append(el("strong", "", person.name), el("small", "", person.studentNo));
      const report = row.insertCell();
      if (person.reportId) {
        report.append(button(person.title, "analysis-report-link", () => window.goReport(person.reportId)));
        if (person.reportScore == null) report.append(el("small", "", "待批改"));
      } else {
        report.append(el("span", "analysis-muted", "未提交"));
      }
      row.insertCell().textContent = display(person.reportScore);
      const edit = button(person.usual == null ? "录入" : display(person.usual), "analysis-edit", () => editUsual(person));
      edit.title = "编辑" + person.name + "的平时分";
      edit.setAttribute("aria-label", edit.title);
      edit.append(icon("pen"));
      const usualCell = row.insertCell();
      usualCell.append(edit);
      row.insertCell().append(el("strong", "analysis-total", display(person.total)));
    }
    wrapper.append(table);
    part.append(wrapper);
    if (book.unmatched) part.append(el("p", "analysis-note", "另有 " + book.unmatched + " 份报告等待与名单匹配，可到收交管理补录学生。"));
    return part;
  }

  function lossList() {
    const part = el("div", "analysis-content");
    if (!book.losses.length) part.append(el("p", "analysis-empty", "当前没有可统计的失分点。"));
    book.losses.slice(0, 10).forEach((group, index) => {
      const section = el("details", "analysis-loss");
      section.open = index === 0;
      const head = el("summary");
      head.append(el("span", "analysis-order", String(index + 1)), el("strong", "", group.point),
        el("span", "analysis-loss-count", group.count + " 人"), icon("chevron"));
      section.append(head);
      for (const detail of group.details) {
        const entry = el("div", "analysis-loss-detail");
        const person = el("div", "analysis-person");
        person.append(el("strong", "", detail.name), el("small", "", detail.studentNo),
          button(detail.title, "analysis-report-link", () => window.goReport(detail.reportId)));
        entry.append(person);
        if (detail.quote) entry.append(el("blockquote", "", "“" + detail.quote + "”"));
        entry.append(el("p", "", detail.reason));
        section.append(entry);
      }
      part.append(section);
    });
    if (book.missingLossData) {
      part.append(el("p", "analysis-note", "有 " + book.missingLossData + " 份历史结果未记录失分点，可重新批改以纳入失分统计。"));
    }
    return part;
  }

  function render() {
    const page = root();
    const top = el("header", "analysis-head");
    const title = el("strong", "analysis-kicker", book.className || "未设置班级");
    const tools = el("div", "analysis-tools");
    for (const [text, format, style] of [["导出 Excel", "xlsx", "primary"], ["导出 PDF", "pdf", "plain"]]) {
      const exportButton = button(text, "btn " + style, event => download(format, event.currentTarget));
      tools.append(exportButton);
    }
    top.append(title, tools);
    const stats = book.stats;
    const metrics = el("div", "analysis-metrics");
    metrics.append(metric("报告平均分", stats.average),
      metric("分数标准差", stats.deviation),
      metric("难度系数", stats.difficulty),
      metric("区分度", stats.discrimination ?? "样本不足"));
    const card = el("section", "panel analysis-card");
    const tabs = el("div", "analysis-tabs");
    tabs.setAttribute("role", "group");
    tabs.setAttribute("aria-label", "选择成绩视图");
    for (const [value, text] of [["grades", "成绩登记表"], ["losses", "失分分析"]]) {
      const b = button(text, "view-button" + (tab === value ? " active" : ""), () => { tab = value; render(); });
      b.setAttribute("aria-pressed", String(tab === value));
      tabs.append(b);
    }
    card.append(tabs, tab === "grades" ? gradeTable() : lossList());
    page.replaceChildren(top, metrics, card);
  }

  window.showAnalytics = async () => {
    const page = root();
    page.hidden = false;
    try {
      book = await api("/api/analytics");
      render();
    } catch (error) {
      page.replaceChildren(el("p", "notice", error.message));
    }
  };
})();
