// E2E Unity stand-in for the /game/ page. Plays the Unity C# side of protocol v5:
// opens the co-creation lab, and turns play / draft-regeneration requests coming from the
// lab into buttons the test agent clicks to choose the outcome.
//
// Configuration comes from the URL fragment (never sent to the server):
//   #launch=<launchUrl>&sid=<sessionId>&itok=<integrationToken>&mock=<mock origin>
// It is copied to sessionStorage so an iframe or page reload keeps working.
(function () {
  "use strict";

  var STORAGE_KEY = "sokoban-e2e-host";
  var PROTOCOL_VERSION = 5;
  var calls = [];
  var pending = null; // {kind: "play"|"regen", ...}
  var config = readConfig();
  var ui = null;

  window.__unityCalls = calls;

  function readConfig() {
    var params = new URLSearchParams((window.location.hash || "").replace(/^#/, ""));
    var fromHash = {
      launch: params.get("launch") || "",
      sid: params.get("sid") || "",
      itok: params.get("itok") || "",
      mock: params.get("mock") || "",
    };
    if (fromHash.launch) {
      try {
        window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(fromHash));
      } catch (_err) {
        /* storage unavailable: config still works for this load */
      }
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      return fromHash;
    }
    try {
      return JSON.parse(window.sessionStorage.getItem(STORAGE_KEY) || "{}");
    } catch (_err) {
      return {};
    }
  }

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (key) {
      node.setAttribute(key, attrs[key]);
    });
    if (text) node.textContent = text;
    return node;
  }

  function buildPanel() {
    var panel = el("section", {
      id: "e2e-unity-standin",
      role: "region",
      "aria-label": "E2E Unity stand-in",
      style:
        "position:fixed;right:8px;top:8px;z-index:2147483647;width:260px;opacity:0.92;" +
        "background:#111;color:#eee;font:12px/1.4 monospace;padding:8px;" +
        "border:2px solid #f5c542;border-radius:4px;",
    });
    panel.appendChild(el("strong", {}, "E2E Unity stand-in"));
    var status = el("p", { id: "e2e-status", role: "status", style: "margin:4px 0;" }, "Booting");
    var actions = el("div", { id: "e2e-actions", style: "display:flex;flex-wrap:wrap;gap:4px;" });
    var log = el("ol", {
      id: "e2e-unity-calls",
      "aria-label": "Unity SendMessage log",
      style: "max-height:120px;overflow:auto;margin:4px 0 0;padding-left:18px;",
    });
    panel.appendChild(status);
    panel.appendChild(actions);
    panel.appendChild(log);
    document.body.appendChild(panel);
    return { status: status, actions: actions, log: log };
  }

  function setStatus(text) {
    if (ui) ui.status.textContent = text;
  }

  function setActions(buttons) {
    if (!ui) return;
    ui.actions.replaceChildren();
    buttons.forEach(function (spec) {
      var button = el("button", { type: "button" }, spec.label);
      button.addEventListener("click", function () {
        setActions([]);
        Promise.resolve()
          .then(spec.run)
          .catch(function (err) {
            setStatus("Action failed: " + (err && err.message ? err.message : String(err)));
            renderIdleActions();
          });
      });
      ui.actions.appendChild(button);
    });
  }

  function renderIdleActions() {
    setActions([
      { label: "Reopen lab", run: openLab },
    ]);
  }

  async function api(path, body, headers) {
    var response = await fetch(path, {
      method: "POST",
      headers: Object.assign({ "Content-Type": "application/json" }, headers || {}),
      body: JSON.stringify(body || {}),
    });
    if (!response.ok) {
      var text = await response.text();
      throw new Error(path + " -> " + response.status + " " + text.slice(0, 200));
    }
    return response.json();
  }

  function openLab() {
    if (!config.launch || !config.sid) {
      setStatus("No launch config. Open /game/#launch=...&sid=... (see run.json).");
      return;
    }
    window.SokobanSetCoCreationPlayBridgeReady(true);
    window.SokobanSetDraftRegenerationBridgeSession(config.sid, PROTOCOL_VERSION);
    window.SokobanShowCoCreationLab(config.launch, config.sid);
    setStatus("Lab open for session " + config.sid.slice(0, 8));
    renderIdleActions();
  }

  // ---- Play attempts (CoCreationPlayBootstrap.ReceiveBrowserPlayRequest) ----

  function parseAttempt(playUrl) {
    var url = new URL(playUrl, window.location.href);
    return {
      attemptId: url.searchParams.get("cocreationAttempt") || "",
      ticket: url.searchParams.get("cocreationPlay") || "",
    };
  }

  async function bootstrapAttempt() {
    var attempt = parseAttempt(pending.playUrl);
    var boot = await api("/api/play-attempts/" + attempt.attemptId + "/bootstrap", {
      ticket: attempt.ticket,
    });
    return { attemptId: attempt.attemptId, token: boot.attemptToken };
  }

  function returnToLab(status) {
    pending = null;
    window.SokobanReturnToCoCreationLab(status);
    setStatus("Returned to lab (" + (status || "ok") + ")");
    renderIdleActions();
  }

  async function playComplete() {
    var a = await bootstrapAttempt();
    var base = "/api/play-attempts/" + a.attemptId;
    await api(base + "/start", { attemptToken: a.token });
    await api(base + "/progress", { attemptToken: a.token, moveCount: 4, pushCount: 1 });
    await api(base + "/complete", {
      attemptToken: a.token,
      durationSeconds: 12,
      moveCount: 9,
      pushCount: 2,
    });
    returnToLab("completed");
  }

  async function playAbandon() {
    var a = await bootstrapAttempt();
    var base = "/api/play-attempts/" + a.attemptId;
    await api(base + "/start", { attemptToken: a.token });
    await api(base + "/progress", { attemptToken: a.token, moveCount: 2, pushCount: 0 });
    await api(base + "/abandon", { attemptToken: a.token, durationSeconds: 5, moveCount: 2 });
    returnToLab("abandoned");
  }

  function onPlayRequest(value) {
    var request = JSON.parse(value || "{}");
    pending = { kind: "play", playUrl: request.playUrl, sessionId: request.sessionId };
    setStatus("Unity: play requested");
    setActions([
      { label: "Play: complete", run: playComplete },
      { label: "Play: abandon", run: playAbandon },
      { label: "Play: load failed", run: function () { returnToLab("load_failed"); } },
      { label: "Play: sync failed", run: function () { returnToLab("sync_failed"); } },
    ]);
  }

  // ---- Draft regeneration (CoCreationEntryController.ReceiveBrowserDraftRegenerationRequest) ----

  function integrationHeaders() {
    return { Authorization: "Bearer " + config.itok };
  }

  function regenBase() {
    return (
      "/api/integrations/sessions/" + pending.sessionId + "/draft-regenerations/" + pending.requestId
    );
  }

  function finishRegen(status) {
    var done = pending;
    pending = null;
    window.SokobanReturnDraftRegeneration(done.sessionId, done.requestId, status);
    setStatus("Draft regeneration " + status);
    renderIdleActions();
  }

  async function regenComplete() {
    if (!config.mock) throw new Error("mock origin missing from launch config");
    var level = await (await fetch(config.mock + "/__mock/level")).json();
    await api(regenBase() + "/claim", {}, integrationHeaders());
    await api(regenBase() + "/complete", { rows: level.rows }, integrationHeaders());
    finishRegen("completed");
  }

  async function regenFail() {
    await api(regenBase() + "/claim", {}, integrationHeaders());
    await api(regenBase() + "/fail", { failureCode: "generation_failed" }, integrationHeaders());
    finishRegen("failed");
  }

  function onRegenRequest(value) {
    var request = JSON.parse(value || "{}");
    pending = { kind: "regen", sessionId: request.sessionId, requestId: request.requestId };
    setStatus("Unity: draft regeneration requested");
    setActions([
      { label: "Regenerate: complete", run: regenComplete },
      { label: "Regenerate: fail", run: regenFail },
      {
        label: "Regenerate: ignore (let it time out)",
        run: function () {
          pending = null;
          setStatus("Ignoring regeneration request");
          renderIdleActions();
        },
      },
    ]);
  }

  // ---- SendMessage entry point ----

  window.__e2eHost = {
    receive: function (gameObject, methodName, value) {
      var entry = { at: new Date().toISOString(), gameObject: gameObject, methodName: methodName };
      calls.push(entry);
      if (ui) ui.log.appendChild(el("li", {}, gameObject + "." + methodName));
      if (methodName === "ReceiveBrowserPlayRequest") onPlayRequest(value);
      else if (methodName === "ReceiveBrowserDraftRegenerationRequest") onRegenRequest(value);
    },
  };

  function whenBridgeReady(callback) {
    var tries = 0;
    var timer = window.setInterval(function () {
      tries += 1;
      if (typeof window.SokobanShowCoCreationLab === "function" && window.SokobanUnityInstance) {
        window.clearInterval(timer);
        callback();
      } else if (tries > 100) {
        window.clearInterval(timer);
        setStatus("Bridge did not initialise (no SokobanShowCoCreationLab)");
      }
    }, 100);
  }

  document.addEventListener("DOMContentLoaded", function () {
    ui = buildPanel();
    whenBridgeReady(openLab);
  });
})();
