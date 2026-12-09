"use strict";

(() => {
  const $ = id => document.getElementById(id);
  const login = $("login-form");
  const form = $("submit-form");
  const dialog = $("submit-dialog");
  let drafts = [];
  let active = 0;
  let reader = null;
  let saving = false;
  let toastTimer;

  function node(tag, text, className) {
    const result = document.createElement(tag);
    if (text !== undefined) result.textContent = text;
    if (className) result.className = className;
    return result;
  }

  function message(id, text) {
    $(id).textContent = text || "";
    $(id).hidden = !text;
  }

  function toast(text) {
    clearTimeout(toastTimer);
    message("toast", text);
    toastTimer = setTimeout(() => message("toast", ""), 3500);
  }

  function signedOut() {
    if (dialog.open) dialog.close();
    reader?.abort();
    $("desk").hidden = true;
    $("logout").hidden = true;
    $("login-view").hidden = false;
    $("loading").hidden = true;
    $("reports").replaceChildren();
    $("notices").replaceChildren();
    $("profile").textContent = "";
    $("deadline").textContent = "";
    $("count").textContent = "";
    login.elements.accessCode.value = "";
  }

  async function request(path, options) {
    let response;
    try {
      response = await fetch(path, options);
    } catch (error) {
      if (error.name === "AbortError") throw error;
      throw new Error("无法连接学生端，请检查网络后重试。");
    }
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data.error || "请求未完成，请重试。");
      error.status = response.status;
      if (response.status === 401 && path !== "/api/login") signedOut();
      throw error;
    }
    return data;
  }

  function post(path, data) {
    return request(path, { method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data) });
  }

  function reportCard(report) {
    const card = node("details", undefined, "student-report");
    const summary = node("summary");
    const grade = report.result;
    summary.append(node("strong", report.title), node("span", grade ? grade.score + " 分" : "待批改", grade ? "row-score" : "pending"));
    card.append(summary);
    const content = node("div", undefined, "report-content");
    if (grade) {
      content.append(node("h3", "总体评语"), node("p", grade.summary));
      if (grade.items?.length) {
        content.append(node("h3", "原文批注"));
        for (const item of grade.items) content.append(node("blockquote", item.quote), node("p", item.comment));
      }
      if (grade.suggestion) content.append(node("h3", "改进建议"), node("p", grade.suggestion));
      const link = node("a", "下载批注 PDF", "download");
      link.href = "/api/reports/" + report.id + "/annotated.pdf";
      link.download = report.title + "-批注.pdf";
      content.append(link);
    }
    if (report.text) {
      const original = node("details", undefined, "student-original");
      original.append(node("summary", "查看提交正文"), node("p", report.text));
      content.append(original);
    }
    card.append(content);
    return card;
  }

  async function loadDesk() {
    const data = await request("/api/student");
    $("profile").textContent = [data.student.name, data.student.studentNo, data.className].filter(Boolean).join(" · ");
    message("deadline", data.deadline ? "提交截止日期 " + data.deadline : "");
    $("count").textContent = data.reports.length + " 份";
    $("reports").replaceChildren(...data.reports.map(reportCard));
    if (!data.reports.length) $("reports").append(node("p", "还没有提交报告。", "empty-reports"));
    $("notices").replaceChildren();
    for (const note of data.notifications) {
      const item = node("div", undefined, "student-notice");
      item.append(node("p", note.message), node("time", note.createdAt, "notice-time"));
      $("notices").append(item);
    }
    if (!data.notifications.length) $("notices").append(node("p", "暂无通知。", "empty-notices"));
    $("login-view").hidden = true;
    $("loading").hidden = true;
    $("logout").hidden = false;
    $("desk").hidden = false;
  }

  login.onsubmit = async event => {
    event.preventDefault();
    const button = event.submitter;
    button.disabled = true;
    message("login-error", "");
    try {
      await post("/api/login", {studentNo: login.elements.studentNo.value.trim(), accessCode: login.elements.accessCode.value.trim()});
      await loadDesk();
      login.reset();
    } catch (error) { message("login-error", error.message); }
    finally { button.disabled = false; }
  };

  $("logout").onclick = async () => {
    try {
      await post("/api/logout", {});
      signedOut();
      message("login-error", "");
      login.elements.studentNo.focus();
    } catch (error) { toast(error.message); }
  };

  function newDraft() {
    const submissionId = Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
    return {title: "", text: "", file: "", submissionId, error: "", submitted: false};
  }

  function capture() {
    const draft = drafts[active];
    if (draft && !draft.submitted) {
      draft.title = form.elements.title.value.trim();
      draft.text = form.elements.text.value.trim();
    }
  }

  function showDraft() {
    const draft = drafts[active];
    const busy = Boolean(saving || reader);
    form.elements.title.value = draft.title;
    form.elements.text.value = draft.text;
    form.elements.title.readOnly = form.elements.text.readOnly = busy || draft.submitted;
    $("draft-select").replaceChildren(...drafts.map((item, index) => new Option(
      (index + 1) + ". " + (item.file || item.title || "手填报告") + (item.submitted ? " · 已提交" : ""), String(index), false, index === active)));
    $("draft-picker").hidden = drafts.length < 2;
    $("draft-select").disabled = $("save").disabled = $("files").disabled = busy;
    $("remove").disabled = busy || draft.submitted;
    $("close-submit").disabled = saving;
    const count = drafts.filter(item => !item.submitted).length;
    $("save").textContent = saving ? "正在提交…" : count > 1 ? "提交 " + count + " 份报告" : "提交报告";
    message("form-error", draft.error);
  }

  $("compose").onclick = () => {
    form.reset();
    drafts = [newDraft()];
    active = 0;
    message("read-progress", "");
    showDraft();
    dialog.showModal();
  };
  $("close-submit").onclick = () => dialog.close();
  dialog.oncancel = event => { if (saving) event.preventDefault(); };
  dialog.onclose = () => { reader?.abort(); reader = null; };
  $("draft-select").onchange = event => { capture(); active = Number(event.target.value); showDraft(); };
  $("remove").onclick = () => {
    drafts.splice(active, 1);
    if (drafts.every(item => item.submitted)) { dialog.close(); return; }
    active = Math.min(active, drafts.length - 1);
    showDraft();
  };

  async function readFiles(files) {
    if (!files.length || reader || saving) return;
    capture();
    const controller = new AbortController();
    reader = controller;
    const current = drafts[active];
    const reuse = !current.file && !current.text && !current.submitted;
    const first = reuse ? active : drafts.length;
    showDraft();
    try {
      for (const [index, file] of Array.from(files).entries()) {
        const draft = (!index && reuse) ? current : newDraft();
        if (!draft.title) draft.title = file.name.replace(/\.[^.]+$/, "");
        draft.file = file.name;
        message("read-progress", "正在读取 " + (index + 1) + " / " + files.length + "：" + file.name);
        try {
          if (file.size > 50 * 1024 * 1024) throw new Error("单个文件最多 50 MB，请缩小文件或粘贴正文。");
          if (!/\.(pdf|docx|txt|png|jpe?g)$/i.test(file.name)) throw new Error("请选择支持的格式，或直接粘贴正文。");
          const data = await request("/api/extract?name=" + encodeURIComponent(file.name), {method: "POST", body: file, signal: controller.signal});
          draft.text = data.text;
        } catch (error) {
          if (controller.signal.aborted) return;
          draft.error = error.message;
        }
        if (controller.signal.aborted) return;
        if (draft !== current) drafts.push(draft);
      }
      active = first;
    } finally {
      if (reader === controller) {
        reader = null;
        $("files").value = "";
        message("read-progress", "");
        showDraft();
      }
    }
  }
  $("files").onchange = event => readFiles(event.target.files);
  const zone = $("drop-zone");
  zone.ondragover = event => { event.preventDefault(); zone.classList.add("dragging"); };
  zone.ondragleave = () => zone.classList.remove("dragging");
  zone.ondrop = event => { event.preventDefault(); zone.classList.remove("dragging"); readFiles(event.dataTransfer.files); };

  form.onsubmit = async event => {
    event.preventDefault();
    if (reader || saving) return;
    capture();
    const incomplete = drafts.findIndex(item => !item.submitted && (!item.title || !item.text));
    if (incomplete >= 0) {
      active = incomplete;
      showDraft();
      form.reportValidity();
      return;
    }
    saving = true;
    showDraft();
    let added = false;
    try {
      for (const [index, draft] of drafts.entries()) {
        if (draft.submitted) continue;
        active = index;
        await post("/api/reports", {title: draft.title, text: draft.text, submissionId: draft.submissionId});
        draft.submitted = true;
        added = true;
      }
      dialog.close();
      toast("已提交 " + drafts.length + " 份报告");
    } catch (error) { drafts[active].error = error.message; }
    finally {
      saving = false;
      showDraft();
      if (added) {
        try { await loadDesk(); }
        catch (error) { toast(error.message); }
      }
    }
  };

  loadDesk().catch(error => {
    signedOut();
    if (error.status !== 401) message("login-error", error.message);
  });
})();
