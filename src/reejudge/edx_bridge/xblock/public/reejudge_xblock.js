function ReejudgeXBlockInit(runtime, element, initArgs) {
  function notifyHeight() {
    var height = Math.max(document.body ? document.body.scrollHeight : 0, 320);
    if (window.parent && window.parent !== window) {
      window.parent.postMessage(
        { type: "plugin.resize", payload: { height: height } },
        "*"
      );
    }
  }

  var domEl = element && element.jquery ? element[0] : element;
  if (domEl && domEl.dataset) {
    domEl.dataset.reejudgeReady = "true";
    if (initArgs && initArgs.problem_id !== undefined && initArgs.problem_id !== null) {
      domEl.dataset.problemId = String(initArgs.problem_id);
    }
  }
  notifyHeight();
}
