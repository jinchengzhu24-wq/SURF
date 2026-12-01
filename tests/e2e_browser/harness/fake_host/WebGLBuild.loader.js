// E2E stub for Unity's WebGL loader. The real sokoban-bridge.js loads this file in place
// of Build/WebGLBuild.loader.js; everything except the Unity C# runtime stays real.
// SendMessage calls that would reach Unity are forwarded to the E2E host controller.
(function () {
  "use strict";
  window.createUnityInstance = function (_canvas, _config, onProgress) {
    if (typeof onProgress === "function") onProgress(1);
    var instance = {
      SendMessage: function (gameObject, methodName, value) {
        window.__e2eHost.receive(gameObject, methodName, value);
      },
      SetFullscreen: function () {},
    };
    return Promise.resolve(instance);
  };
})();
