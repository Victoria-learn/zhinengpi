"use strict";
(() => {
  const titles = {grading:"报告批改", collection:"收交管理", analytics:"成绩与失分分析"};
  let reviewId;

  async function refreshReports() {
    const data = await api("/api/workspace");
    reports = data.reports;
    reference = data.reference;
    courseGoals = data.goals || [];
    remembered = data.remembered;
    configured = data.configured;
    updateModelLabel();
    if (!reports.some(r => r.id === selectedId)) selectedId = reports.length ? reports[0].id : null;
    render();
  }
  async function navigate(destination, refresh = true) {
    const page = Object.hasOwn(titles, destination) ? destination : "grading";
    history.replaceState(null, "", "#" + page);
    $("#page-title").textContent = titles[page];
    $("#open-upload").hidden = page !== "grading";
    $("#workspace").hidden = page !== "grading";
    for (const name of ["collection","analytics"]) $("#" + name + "-page").hidden = page !== name;
    for (const item of document.querySelectorAll("[data-page]")) {
      if (item.dataset.page === page) item.setAttribute("aria-current","page");
      else item.removeAttribute("aria-current");
    }
    try {
      if (page === "grading" && refresh) await refreshReports();
      if (page === "collection") await window.showCollection();
      if (page === "analytics") await window.showAnalytics();
    } catch (error) { toast(error.message); }
  }
  window.goReport = async id => {
    await navigate("grading");
    selectReport(id);
    $("#report-title").scrollIntoView({block:"nearest"});
  };
  document.querySelectorAll("[data-page]").forEach(button => {
    button.onclick = () => navigate(button.dataset.page);
  });
  const openInitialPage = () => navigate(location.hash.slice(1), false);
  if ($("#load-state").hidden) openInitialPage();
  else document.addEventListener("workspace-ready", openInitialPage, {once: true});

  $("#review").onclick = async () => {
    const report = reports.find(r => r.id === selectedId);
    reviewId = selectedId;
    $("#review-score").value = report.result.score;
    $("#review-summary").value = report.result.summary;
    $("#restore-review").hidden = !report.canRestore;
    notice("#review-error");
    const historyBox = $("#review-history");
    historyBox.replaceChildren();
    $("#review-dialog").showModal();
    try {
      const {history} = await api("/api/reports/" + reviewId + "/review");
      if (history.length) {
        historyBox.append(el("h3","","复核记录"));
        for (const item of history) historyBox.append(el("p","",item.changedAt + "　" + item.action + " · " + item.score + " 分　" + item.comment));
      }
    } catch (error) { notice("#review-error",error.message); }
  };
  async function finishReview(restore) {
    const path = "/api/reports/" + reviewId + (restore ? "/restore" : "/review");
    try {
      const {report} = await sendJson(path, restore ? "POST" : "PUT", restore ? {} : {
        score:Number($("#review-score").value),summary:$("#review-summary").value.trim()
      });
      reports[reports.findIndex(r => r.id === reviewId)] = report;
      $("#review-dialog").close();
      render();
      toast(restore ? "已恢复原批改结果" : "复核结果已保存");
    } catch (error) { notice("#review-error",error.message); }
  }
  $("#review-form").onsubmit = event => { event.preventDefault(); finishReview(false); };
  $("#restore-review").onclick = () => finishReview(true);
})();
