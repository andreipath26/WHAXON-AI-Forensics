(function () {
  "use strict";
  const state = Object.create(null);
  const listeners = new Set();

  function notify() {
    const snapshot = Object.freeze(JSON.parse(JSON.stringify(state)));
    listeners.forEach(function (listener) { try { listener(snapshot); } catch (_) {} });
    document.dispatchEvent(new CustomEvent("whaxon:state", { detail: snapshot }));
  }

  function set(path, value) {
    const keys = String(path || "").split(".").filter(Boolean);
    if (!keys.length) return;
    let cursor = state;
    keys.slice(0, -1).forEach(function (key) {
      if (!cursor[key] || typeof cursor[key] !== "object") cursor[key] = {};
      cursor = cursor[key];
    });
    cursor[keys[keys.length - 1]] = value;
    notify();
  }

  function get(path, fallback) {
    const value = String(path || "").split(".").filter(Boolean).reduce(
      function (cursor, key) { return cursor == null ? undefined : cursor[key]; }, state
    );
    return value === undefined ? fallback : value;
  }

  async function refresh(url, targetPath) {
    const response = await fetch(url, { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error("state request failed: " + response.status);
    const payload = await response.json();
    if (targetPath) set(targetPath, payload);
    else Object.keys(payload || {}).forEach(function (key) { state[key] = payload[key]; });
    notify();
    return payload;
  }

  function bind(root) {
    (root || document).querySelectorAll("[data-whaxon-bind]").forEach(function (element) {
      const path = element.getAttribute("data-whaxon-bind");
      const render = function () {
        const value = get(path, "");
        element.textContent = typeof value === "object" ? JSON.stringify(value) : String(value);
      };
      listeners.add(render);
      render();
    });
    (root || document).querySelectorAll("[data-whaxon-fetch]").forEach(function (element) {
      const url = element.getAttribute("data-whaxon-fetch");
      const target = element.getAttribute("data-whaxon-target") || "";
      refresh(url, target).catch(function (error) {
        element.setAttribute("data-state-error", error.message);
      });
    });
  }

  window.WHAXON_UI = Object.freeze({
    get: get,
    set: set,
    refresh: refresh,
    subscribe: function (listener) { listeners.add(listener); return function () { listeners.delete(listener); }; },
    bind: bind,
  });
  document.addEventListener("DOMContentLoaded", function () {
    bind(document);
    refresh("/api/v2/frontend/state?route=" + encodeURIComponent(location.pathname), "frontend").catch(function () {});
  });
})();
