/* 浏览器模式下，把 pywebview.api 用 fetch 映射到本地 HTTP API。
   桌面壳（pywebview）里有原生 window.pywebview 时不生效。 */
(function () {
  if (window.pywebview && window.pywebview.api) return;

  const call = (name) => (...args) => {
    const params = {};
    const argNames = {
      state: [], search_image: ["data_url", "scope", "fmt", "top", "min_score", "text"],
      search_text: ["q", "scope", "fmt", "top", "min_score"], thumb: ["path", "page"],
      text_index_start: ["workers"], text_index_pause: [], text_index_resume: [],
      text_index_stop: [], text_index_status: [],
      open_file: ["path"], reveal: ["path"], copy_path: ["path"],
      set_close_mode: ["mode"], set_setting: ["key", "value"],
      add_root: ["path"], remove_root: ["path"],
      close_action: ["act"], ui_log: ["msg"], set_scope: ["scope"],
      index_start: ["speed", "limit", "root"], index_pause: [], index_resume: [],
      index_stop: [], index_status: [], index_storage: [],
      change_index_dir: ["path", "migrate"],
      search_upload: ["name", "data", "scope", "fmt", "top", "min_score"],
      set_autostart: ["enabled"], clear_thumbs: [], open_index_dir: [], rebuild_index: [],
    }[name] || [];
    argNames.forEach((k, i) => { if (i < args.length) params[k] = args[i]; });
    return fetch("/api/" + name, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    })
      .then((r) => r.json())
      .then((j) => {
        if (!j.ok) throw new Error(j.error || "api error");
        return j.data;
      });
  };

  const methods = ["state", "search_image", "search_text", "thumb", "grab_clipboard",
    "open_file", "reveal", "copy_path", "minimize", "close_action", "set_close_mode",
    "set_scope", "add_root", "remove_root", "ui_log", "quit", "pick_image",
    "set_setting", "index_start", "index_pause", "index_resume", "index_stop", "index_status",
    "index_storage", "change_index_dir", "search_upload",
    "set_autostart", "clear_thumbs", "open_index_dir", "rebuild_index",
    "text_index_start", "text_index_pause", "text_index_resume",
    "text_index_stop", "text_index_status"];
  const api = {};
  methods.forEach((m) => { api[m] = call(m); });

  window.pywebview = { api: api };
  window.__isBrowserMode = true;
})();
