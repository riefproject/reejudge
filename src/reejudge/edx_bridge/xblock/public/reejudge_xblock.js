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

  element.dataset.reejudgeReady = "true";
  if (initArgs && initArgs.problem_id !== undefined) {
    element.dataset.problemId = String(initArgs.problem_id);
  }
  notifyHeight();
}
