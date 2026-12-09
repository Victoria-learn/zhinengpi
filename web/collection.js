(() => {
  "use strict";
  const root = document.getElementById("collection-page");
  if (!root) return;
  let state;
  let filter = "all";
  const labels = {graded: "已批改", submitted: "待批改", missing: "未提交"};
  const cell = (value) => {
    const td = document.createElement("td");
    td.textContent = value;
    return td;
  };
  function button(label, handler) {
    const element = document.createElement("button");
    element.type = "button";
    element.className = "coll-link";
    element.textContent = label;
    element.addEventListener("click", handler);
    return element;
  }
  function dateTime(iso) {
    return iso.slice(0, 16).replace("T", " ");
  }
  async function request(path, method = "GET", data) {
    const options = {method};
    if (data) {
      options.headers = {"Content-Type": "application/json"};
      options.body = JSON.stringify(data);
    }
    const response = await fetch("/api/collection" + path, options);
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "收交信息读取失败，请重试。");
    return result;
  }
  root.innerHTML = `
    <div class="coll-banner">
      <div><h2 data-class></h2><p data-deadline></p></div>
      <button type="button" class="btn plain" data-settings>班级设置</button>
    </div>
    <div class="coll-metrics" role="group" aria-label="按收交状态筛选"></div>
    <section class="panel coll-panel">
      <div class="coll-title"><div><h2>收交名单</h2></div>
        <div class="coll-tools"><button type="button" class="btn plain" data-roster>补录名单</button><button type="button" class="btn primary" data-remind>催交未交学生</button></div>
      </div>
      <p data-feedback class="coll-feedback" role="status" hidden></p>
      <div class="coll-overflow"><table><thead><tr><th>学生</th><th>学号</th><th>个人提交码</th><th>提交状态</th><th>最新报告</th><th>最近催交</th></tr></thead><tbody data-students></tbody></table></div>
    </section>
    <section class="panel coll-panel" data-unmatched hidden><div class="coll-title"><div><h2>待核对提交</h2></div></div>
      <div class="coll-overflow"><table><thead><tr><th>提交人</th><th>学号</th><th>报告</th><th>操作</th></tr></thead><tbody></tbody></table></div>
    </section>
    <dialog data-dialog aria-labelledby="coll-dialog-title"><form>
      <header class="dialog-head"><h2 id="coll-dialog-title"></h2><button type="button" class="icon-btn" data-close aria-label="关闭">×</button></header>
      <div class="form-body"><div data-setup-fields><label>班级名称<input name="className" autocomplete="off" required></label>
        <label>提交截止日期（选填）<input type="date" name="deadline"></label>
        </div>
        <div data-roster-fields><label>学生名单（学号、姓名、选填邮箱）<textarea name="roster" rows="7" placeholder="每行一位同学，支持从表格粘贴。" required></textarea></label>
        </div>
        <p data-dialog-error class="notice" role="alert" hidden></p>
      </div><footer class="dialog-foot"><button type="button" class="btn plain" data-close>取消</button><button type="submit" class="btn primary">保存</button></footer>
    </form></dialog>`;
  const find = (s) => root.querySelector(s);
  const form = find("form");
  const dialog = find("[data-dialog]");
  let editMode = "settings";

  function feedback(text, failed = false) {
    const panel = find("[data-feedback]");
    panel.textContent = text;
    panel.hidden = !text;
    panel.classList.toggle("error", failed);
  }
  function openForm(mode, initialText = "") {
    editMode = mode;
    const settings = mode === "settings";
    find("#coll-dialog-title").textContent = settings ? "班级设置" : "录入班级名单";
    find("[data-setup-fields]").hidden = !settings;
    find("[data-roster-fields]").hidden = settings;
    form.elements.className.disabled = !settings;
    form.elements.deadline.disabled = !settings;
    form.elements.roster.disabled = settings;
    form.elements.className.value = state.className;
    form.elements.deadline.value = state.deadline;
    form.elements.roster.value = initialText;
    find("[data-dialog-error]").hidden = true;
    dialog.showModal();
  }
  function render() {
    find("[data-class]").textContent = state.className || "未设置班级";
    find("[data-settings]").textContent = state.className ? "班级设置" : "设置班级";
    find("[data-deadline]").textContent = state.deadline ? "报告提交截止于 " + state.deadline : "未设置截止日期";
    find("[data-roster]").textContent = state.students.length ? "补录名单" : "录入名单";
    const options = [
      ["all", "应交人数", state.counts.total], ["submitted", "已提交", state.counts.submitted],
      ["missing", "未提交", state.counts.missing], ["graded", "已批改", state.counts.graded],
    ];
    const metricBar = find(".coll-metrics");
    metricBar.replaceChildren();
    for (const [key, caption, count] of options) {
      const metric = button("", () => { filter = key; render(); });
      metric.className = "coll-metric";
      metric.setAttribute("aria-pressed", String(key === filter));
      const label = document.createElement("span");
      label.textContent = caption;
      const value = document.createElement("strong");
      value.textContent = count;
      metric.append(label, value);
      metricBar.append(metric);
    }
    const students = state.students.filter(s => filter === "all" || (filter === "submitted" ? s.status !== "missing" : s.status === filter));
    find("[data-remind]").disabled = !state.counts.missing;
    const body = find("[data-students]");
    body.replaceChildren();
    for (const s of students) {
      const row = document.createElement("tr");
      const status = cell("");
      const badge = document.createElement("span");
      badge.className = "coll-badge " + s.status;
      badge.textContent = labels[s.status];
      status.append(badge);
      const report = cell("—");
      if (s.reportId) {
        report.replaceChildren(button(s.reportTitle, () => window.goReport(s.reportId)));
        if (s.reportCount > 1) report.append(document.createTextNode("（共 " + s.reportCount + " 份）"));
      }
      const notice = cell(s.lastNoticeAt ? dateTime(s.lastNoticeAt) : "—");
      const delivery = {sending: "投递中", sent: "已发送", failed: "发送失败"};
      for (const [channel, channelStatus] of [["邮件", s.emailStatus], ["企业微信", s.wecomStatus]]) {
        if (channelStatus) {
          const detail = document.createElement("small");
          detail.className = "coll-channel " + channelStatus;
          detail.textContent = channel + delivery[channelStatus];
          notice.append(detail);
        }
      }
      const access = cell("");
      if (s.accessCode) {
        const code = document.createElement("code");
        code.className = "coll-access-code";
        code.textContent = s.accessCode;
        access.append(code);
      }
      row.append(cell(s.name), cell(s.studentNo), access, status, report, notice);
      body.append(row);
    }
    if (!students.length) {
      const row = document.createElement("tr");
      const empty = cell(state.students.length ? "当前筛选下没有学生。" : "尚未录入班级名单。");
      empty.colSpan = 6;
      row.append(empty);
      body.append(row);
    }
    find("[data-unmatched]").hidden = !state.unmatched.length;
    const unlisted = find("[data-unmatched] tbody");
    unlisted.replaceChildren();
    for (const report of state.unmatched) {
      const row = document.createElement("tr");
      const title = cell("");
      title.append(button(report.title, () => window.goReport(report.id)));
      const actions = cell("");
      actions.append(button("补录名单", () => openForm("roster", [report.studentNo, report.student].filter(Boolean).join(" "))));
      row.append(cell(report.student), cell(report.studentNo || "—"), title, actions);
      unlisted.append(row);
    }
  }
  find("[data-settings]").onclick = () => openForm("settings");
  find("[data-roster]").onclick = () => openForm("roster");
  root.querySelectorAll("[data-close]").forEach(b => { b.onclick = () => dialog.close(); });
  form.onsubmit = async (event) => {
    event.preventDefault();
    const save = form.querySelector("[type=submit]");
    save.disabled = true;
    try {
      state = editMode === "settings"
        ? await request("/settings", "PUT", {className: form.elements.className.value, deadline: form.elements.deadline.value})
        : await request("/roster", "POST", {text: form.elements.roster.value});
      dialog.close();
      render();
      feedback(editMode === "settings" ? "班级设置已保存。" : "已更新 " + state.updated + " 位学生的名单信息。");
    } catch (error) {
      find("[data-dialog-error]").textContent = error.message;
      find("[data-dialog-error]").hidden = false;
    } finally {
      save.disabled = false;
    }
  };
  find("[data-remind]").onclick = async (event) => {
    const action = event.currentTarget;
    action.disabled = true;
    try {
      state = await request("/remind", "POST", {});
      render();
      feedback(state.created ? "已向 " + state.created + " 位未交学生发送站内提醒，可在学生端查看。" : "今日已提醒所有当前未交学生。");
    } catch (error) {
      feedback(error.message, true);
    } finally {
      action.disabled = !state.counts.missing;
    }
  };
  window.showCollection = async function () {
    root.hidden = false;
    try {
      state = await request("");
      feedback("");
      render();
    } catch (error) {
      feedback(error.message, true);
    }
  };
})();
