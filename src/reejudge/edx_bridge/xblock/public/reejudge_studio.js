function ReejudgeStudioInit(runtime, element, initArgs) {
  var domEl = element && element.jquery ? element[0] : element;
  if (!domEl) {
    return;
  }

  domEl.__reejudgeStudioRuntime = runtime;
  if (domEl.dataset) {
    domEl.dataset.reejudgeStudioReady = "true";
    if (initArgs && initArgs.problem_id !== undefined && initArgs.problem_id !== null) {
      domEl.dataset.problemId = String(initArgs.problem_id);
    }
    if (initArgs && initArgs.update_fields_url) {
      domEl.dataset.updateFieldsUrl = String(initArgs.update_fields_url);
    }
  }

  domEl.addEventListener("reejudge:studio-saved", function () {
    if (runtime && typeof runtime.notify === "function") {
      runtime.notify("save", { state: "start" });
      runtime.notify("save", { state: "end" });
    }
  });

  domEl.addEventListener("reejudge:studio-cancel", function () {
    if (runtime && typeof runtime.notify === "function") {
      runtime.notify("cancel", {});
    }
  });

  if (typeof window !== "undefined") {
    window.dispatchEvent(
      new CustomEvent("reejudge:studio-mount-ready", {
        detail: { element: domEl, initArgs: initArgs || {} },
      })
    );
  }
}
