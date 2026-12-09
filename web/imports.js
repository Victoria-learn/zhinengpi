"use strict";

(() => {
  const form = $("#upload-form");
  const dialog = $("#upload-dialog");
  const picker = $("#report-file");
  const referenceDialog = $("#reference-dialog");
  const fields = ["title", "student", "studentNo", "course", "className", "text"];
  const fileTypes = /\.(pdf|docx|txt|png|jpe?g)$/i;
  let drafts = [];
  let active = 0;
  let extraction = null;
  let referenceExtraction = null;
  let saving = false;

  function blank() {
    return {submissionId: crypto.randomUUID(), title: "", student: "", studentNo: "",
      course: "", className: "", text: "", fileName: "", problem: "", saved: false};
  }

  function filenameInfo(name) {
    const stem = name.replace(/\.[^.]+$/, "");
    const parts = stem.split(/\s*[-_－＿]\s*/);
    if (parts.length >= 4 && parts.slice(0, 3).every(Boolean) && /^[A-Za-z0-9]+$/.test(parts[3])) {
      const [course, className, student, studentNo, ...title] = parts;
      return {course, className, student, studentNo, title: title.join("-") || course + "实训报告"};
    }
    return {title: stem};
  }

  function copyFields() {
    const draft = drafts[active];
    if (draft && !draft.saved) {
      for (const name of fields) draft[name] = form.elements.namedItem(name).value.trim();
    }
  }

  function updateDraftForm() {
    const draft = drafts[active];
    const busy = Boolean(extraction || saving);
    for (const name of fields) {
      const field = form.elements.namedItem(name);
      field.value = draft[name];
      field.readOnly = draft.saved || busy;
    }
    const select = $("#import-current");
    select.replaceChildren(...drafts.map((item, index) => new Option(
      (index + 1) + ". " + (item.fileName || item.title || "手填报告") + (item.saved ? " · 已保存" : ""),
      String(index), false, index === active)));
    $("#import-list").hidden = drafts.length < 2;
    $("#import-remove").disabled = busy || draft.saved;
    select.disabled = busy;
    picker.disabled = busy;
    const button = $("#submit-upload");
    button.disabled = busy;
    const remaining = drafts.filter(item => !item.saved).length;
    button.textContent = saving ? "正在保存…" : remaining > 1 ? "保存 " + remaining + " 份报告" : "保存报告";
    $("#file-hint").textContent = draft.fileName || "选择或拖入报告文件";
    $("#import-status").textContent = "";
    notice("#upload-error", draft.problem);
    for (const close of dialog.querySelectorAll("[data-close]")) close.disabled = saving;
  }

  $("#open-upload").onclick = () => {
    form.reset();
    active = 0;
    drafts = [blank()];
    updateDraftForm();
    dialog.showModal();
  };
  dialog.addEventListener("close", () => { extraction?.abort(); extraction = null; });
  dialog.addEventListener("cancel", event => { if (saving) event.preventDefault(); });

  function extract(file, signal) {
    if (file.size > 50 * 1024 * 1024) throw new Error("单个文件上限为 50 MB，请缩小文件或粘贴正文。");
    return api("/api/extract?name=" + encodeURIComponent(file.name), {method: "POST", body: file, signal});
  }

  async function importFiles(files) {
    if (!files.length || extraction || saving) return;
    copyFields();
    const controller = new AbortController();
    extraction = controller;
    updateDraftForm();
    let first = drafts.length;
    const current = drafts[active];
    const reuseBlank = !current.fileName && !current.text && !current.saved;
    try {
      for (const [index, file] of [...files].entries()) {
        $("#import-status").textContent = "正在读取 " + (index + 1) + " / " + files.length + "：" + file.name;
        const draft = reuseBlank && index === 0 ? current : blank();
        const metadata = filenameInfo(file.name);
        for (const key of Object.keys(metadata)) {
          if (!draft[key]) draft[key] = metadata[key];
        }
        draft.fileName = file.name;
        try {
          if (!fileTypes.test(file.name)) throw new Error("这份文件格式暂不支持，可移除或手动粘贴正文。");
          const data = await extract(file, controller.signal);
          draft.text = data.text;
        } catch (error) {
          if (error.name === "AbortError") return;
          draft.problem = error.message;
        }
        if (controller.signal.aborted) return;
        if (draft === current) first = active;
        else drafts.push(draft);
      }
      active = first;
    } finally {
      if (extraction === controller) {
        extraction = null;
        picker.value = "";
        updateDraftForm();
      }
    }
  }

  picker.onchange = event => importFiles(event.target.files);
  const zone = $("#file-zone");
  zone.ondragover = event => { event.preventDefault(); zone.classList.add("dragging"); };
  zone.ondragleave = () => zone.classList.remove("dragging");
  zone.ondrop = event => {
    event.preventDefault(); zone.classList.remove("dragging");
    importFiles(event.dataTransfer.files);
  };
  $("#import-current").onchange = (event) => {
    copyFields();
    active = Number(event.target.value);
    updateDraftForm();
  };
  $("#import-remove").onclick = () => {
    drafts.splice(active, 1);
    active = Math.min(active, drafts.length - 1);
    // All remaining drafts can already have been saved after a partial submission.
    if (drafts.every(draft => draft.saved)) { dialog.close(); return; }
    updateDraftForm();
  };

  form.onsubmit = async event => {
    event.preventDefault();
    if (extraction || saving) return;
    copyFields();
    const missing = drafts.findIndex(draft => !draft.saved && (!draft.title || !draft.student || !draft.text));
    if (missing >= 0) {
      active = missing;
      updateDraftForm();
      form.reportValidity();
      return;
    }
    saving = true;
    updateDraftForm();
    const submitted = [];
    try {
      for (const [index, draft] of drafts.entries()) {
        if (draft.saved) continue;
        active = index;
        const body = Object.fromEntries(fields.map(key => [key, draft[key]]));
        body.submissionId = draft.submissionId;
        const {report} = await sendJson("/api/reports", "POST", body);
        draft.saved = true;
        draft.problem = "";
        reports.unshift(report);
        submitted.push(report);
      }
      dialog.close();
      toast(drafts.length === 1 ? "报告已保存" : drafts.length + " 份报告已保存");
    } catch (error) {
      drafts[active].problem = error.message;
    } finally {
      saving = false;
      updateDraftForm();
      if (submitted.length) selectReport(submitted[submitted.length - 1].id);
    }
  };

  const referenceForm = $("#reference-form");
  const referenceInput = $("#reference-input");
  const referenceFile = $("#reference-file");
  $("#open-reference").onclick = () => {
    referenceForm.reset();
    referenceInput.value = reference;
    $("#course-goals").value = courseGoals.join("\n");
    $("#reference-file-name").textContent = "导入参考答案";
    notice("#reference-error");
    referenceDialog.showModal();
  };
  referenceDialog.addEventListener("close", () => { referenceExtraction?.abort(); });
  referenceFile.onchange = async () => {
    const file = referenceFile.files[0];
    if (!file) return;
    const controller = new AbortController();
    referenceExtraction = controller;
    referenceFile.disabled = true;
    referenceForm.querySelector("[type=submit]").disabled = true;
    referenceInput.readOnly = true;
    $("#reference-file-name").textContent = "正在读取参考答案…";
    notice("#reference-error");
    try {
      const data = await extract(file, controller.signal);
      referenceInput.value = data.text;
      $("#reference-file-name").textContent = file.name;
    } catch (error) {
      if (error.name !== "AbortError") notice("#reference-error", error.message);
      $("#reference-file-name").textContent = "重新选择参考答案";
    } finally {
      referenceExtraction = null;
      referenceInput.readOnly = false;
      referenceFile.disabled = false;
      referenceFile.value = "";
      referenceForm.querySelector("[type=submit]").disabled = false;
    }
  };
  referenceForm.onsubmit = async event => {
    event.preventDefault();
    const button = event.submitter;
    button.disabled = true;
    try {
      const data = await sendJson("/api/reference", "PUT", {reference: referenceInput.value, goals: $("#course-goals").value});
      reference = data.reference;
      courseGoals = data.goals;
      referenceDialog.close();
      toast("参考答案已保存");
    } catch (error) {
      notice("#reference-error", error.message);
    } finally { button.disabled = false; }
  };
})();
