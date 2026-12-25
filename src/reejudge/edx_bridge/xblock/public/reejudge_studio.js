(function (global) {
  if (typeof global.ReejudgeStudioInit === "function") {
    return;
  }

  function ensureStudioBundleLoaded() {
    if (typeof document === "undefined") {
      return;
    }
    if (document.querySelector('script[data-reejudge-studio-bundle="true"]')) {
      return;
    }
    var scriptEl = document.createElement("script");
    scriptEl.type = "module";
    scriptEl.src = "/oj-assets/reejudge-studio.js";
    scriptEl.dataset.reejudgeStudioBundle = "true";
    scriptEl.addEventListener("error", function () {
      if (scriptEl.parentNode) {
        scriptEl.parentNode.removeChild(scriptEl);
      }
    });
    (document.head || document.documentElement).appendChild(scriptEl);
  }

  global.ReejudgeStudioInit = function ReejudgeStudioInit(runtime, element, initArgs) {
    var domEl = element && element.jquery ? element[0] : element;
    if (!domEl) {
      return;
    }

    var shellEl =
      domEl.matches && domEl.matches(".reejudge-studio-shell")
        ? domEl
        : domEl.querySelector
          ? domEl.querySelector(".reejudge-studio-shell")
          : null;

    domEl.__reejudgeStudioRuntime = runtime;
    if (domEl.dataset) {
      domEl.dataset.reejudgeStudioReady = "true";
    }
    if (shellEl && shellEl.dataset && initArgs) {
      if (initArgs.problem_id !== undefined && initArgs.problem_id !== null) {
        shellEl.dataset.problemId = String(initArgs.problem_id);
      }
      if (initArgs.update_fields_url) {
        shellEl.dataset.updateFieldsUrl = String(initArgs.update_fields_url);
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

    ensureStudioBundleLoaded();

    if (typeof window !== "undefined") {
      window.dispatchEvent(
        new CustomEvent("reejudge:studio-mount-ready", {
          detail: { element: shellEl || domEl, initArgs: initArgs || {} },
        })
      );
    }
  };
})(window);
