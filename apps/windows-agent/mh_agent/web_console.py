"""Monochrome 3D-style Browser Web Console for MH Assistant (served by live_host & Cloudflare Worker)."""

WEB_CONSOLE_HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>MH Assistant • Web Remote Control</title>
  <style>
    :root {
      --bg: #08080a;
      --card: #121216;
      --border: rgba(255,255,255,0.12);
      --text: #f5f5f7;
      --muted: #8e8e93;
      --accent: #ffffff;
      --blue: #3b82f6;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
      background: radial-gradient(circle at top, #18181f 0%, var(--bg) 60%);
      color: var(--text);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 12px 20px;
      border-bottom: 1px solid var(--border);
      background: rgba(14,14,18,0.88);
      backdrop-filter: blur(12px);
      gap: 12px;
      flex-wrap: wrap;
    }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 800; font-size: 18px; }
    .badge {
      width: 34px; height: 34px; border-radius: 50%;
      border: 2px solid #fff; display: grid; place-items: center;
      font-size: 13px; background: #0d0d10;
    }
    .status-pill {
      font-size: 12px; padding: 6px 12px; border-radius: 999px;
      border: 1px solid var(--border); background: #18181d; color: var(--muted);
    }
    .status-pill.ok { color: #86efac; border-color: rgba(134,239,172,0.35); }
    main {
      flex: 1;
      display: grid;
      grid-template-columns: 300px 1fr;
      gap: 14px;
      padding: 14px;
    }
    @media (max-width: 900px) { main { grid-template-columns: 1fr; } }
    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 14px;
      box-shadow: 0 14px 34px rgba(0,0,0,0.45);
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    h3 { margin: 0; font-size: 11px; letter-spacing: 1px; color: var(--muted); text-transform: uppercase; }
    input, button {
      font: inherit;
      border-radius: 10px;
      border: 1px solid var(--border);
      padding: 10px 12px;
      background: #0b0b0e;
      color: var(--text);
    }
    input.code-input {
      text-align: center;
      font-size: 22px;
      font-weight: 700;
      letter-spacing: 4px;
    }
    button {
      cursor: pointer;
      font-weight: 600;
      background: #1c1c22;
    }
    button.primary {
      background: #ffffff;
      color: #09090b;
      border: none;
    }
    button:disabled { opacity: 0.5; cursor: not-allowed; }
    .peer-item {
      display: flex; align-items: center; justify-content: space-between;
      gap: 8px; padding: 8px 10px; border-radius: 10px;
      border: 1px solid var(--border); background: #0e0e12; font-size: 13px;
    }
    .peer-item.active { border-color: var(--blue); }
    .viewer-wrap {
      display: flex; flex-direction: column; gap: 10px; height: 100%;
    }
    .toolbar {
      display: flex; gap: 8px; flex-wrap: wrap; align-items: center;
    }
    .toolbar input { flex: 1; min-width: 180px; }
    .screen-box {
      flex: 1;
      min-height: 440px;
      background: #000;
      border: 1px solid var(--border);
      border-radius: 14px;
      display: grid;
      place-items: center;
      overflow: hidden;
      position: relative;
      outline: none;
    }
    .screen-box img {
      max-width: 100%;
      max-height: 100%;
      object-fit: contain;
      user-select: none;
      -webkit-user-drag: none;
      cursor: crosshair;
    }
    .apps-list {
      max-height: 220px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
  </style>
</head>
<body>
  <header>
    <div class="brand"><div class="badge">MH</div>MH Assistant <span style="font-weight:400;color:var(--muted);font-size:13px;">Web Remote</span></div>
    <div id="statusPill" class="status-pill">Disconnected</div>
  </header>
  <main>
    <aside class="card">
      <h3>Pair With 6-Digit Code</h3>
      <input id="codeInput" class="code-input" maxlength="8" placeholder="482910" />
      <button id="pairBtn" class="primary">Pair &amp; Connect</button>

      <h3 style="margin-top:6px;">Saved Devices (1-Click Switch)</h3>
      <div id="peersList" style="display:flex;flex-direction:column;gap:6px;"></div>

      <h3 style="margin-top:6px;">Remote Installed Apps</h3>
      <button id="refreshAppsBtn">Refresh Apps</button>
      <div id="appsList" class="apps-list"></div>
    </aside>

    <section class="card viewer-wrap">
      <div class="toolbar">
        <input id="cmdInput" placeholder="Command (e.g. open chrome, notepad kholo, system status batao)..." />
        <button id="runCmdBtn" class="primary">Run</button>
        <input id="typeInput" placeholder="Type text to remote PC..." />
        <button id="sendTypeBtn">Type</button>
        <button id="fsBtn">Fullscreen</button>
      </div>
      <div id="screenBox" class="screen-box" tabindex="0">
        <span id="placeholderTxt" style="color:var(--muted);">Enter 6-digit Pairing Code or select a saved device to view &amp; control.</span>
        <img id="screenImg" alt="" style="display:none;" />
      </div>
      <div class="toolbar" style="font-size:12px;color:var(--muted);">
        <span>Click screen to focus keyboard • Left/Right click, Double-click, Drag &amp; Scroll supported</span>
        <span style="margin-left:auto;" id="keyShortcutBtns">
          <button type="button" data-key="win+d">Desktop</button>
          <button type="button" data-key="alt+tab">Alt+Tab</button>
          <button type="button" data-key="alt+f4">Close App</button>
          <button type="button" data-key="delete">Delete</button>
        </span>
      </div>
    </section>
  </main>

  <script>
    const RELAY_URL = (location.hostname === "relay.mediazhub.com")
      ? "wss://relay.mediazhub.com"
      : "wss://relay.mediazhub.com";
    const STORAGE_KEY = "mh_web_saved_peers_v1";

    let ws = null;
    let activePeer = null;
    let clientId = "web-" + Math.random().toString(36).slice(2, 8);
    let lastMoveTs = 0;

    const statusPill = document.getElementById("statusPill");
    const codeInput = document.getElementById("codeInput");
    const pairBtn = document.getElementById("pairBtn");
    const peersList = document.getElementById("peersList");
    const appsList = document.getElementById("appsList");
    const screenBox = document.getElementById("screenBox");
    const screenImg = document.getElementById("screenImg");
    const placeholderTxt = document.getElementById("placeholderTxt");
    const cmdInput = document.getElementById("cmdInput");
    const typeInput = document.getElementById("typeInput");

    function setStatus(txt, ok = false) {
      statusPill.textContent = txt;
      statusPill.className = "status-pill" + (ok ? " ok" : "");
    }

    function loadPeers() {
      try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]"); }
      catch { return []; }
    }

    function savePeer(peer) {
      const peers = loadPeers().filter(p => p.host_id !== peer.host_id);
      peers.unshift(peer);
      localStorage.setItem(STORAGE_KEY, JSON.stringify(peers));
      renderPeers();
    }

    function removePeer(hostId) {
      const peers = loadPeers().filter(p => p.host_id !== hostId);
      localStorage.setItem(STORAGE_KEY, JSON.stringify(peers));
      renderPeers();
    }

    function renderPeers() {
      const peers = loadPeers();
      peersList.innerHTML = "";
      if (!peers.length) {
        peersList.innerHTML = '<div style="color:var(--muted);font-size:12px;">No saved devices yet.</div>';
        return;
      }
      for (const p of peers) {
        const div = document.createElement("div");
        div.className = "peer-item" + (activePeer && activePeer.host_id === p.host_id ? " active" : "");
        const span = document.createElement("span");
        span.textContent = `${p.host_name || p.host_id}`;
        const btns = document.createElement("div");
        btns.style.display = "flex";
        btns.style.gap = "4px";
        const cBtn = document.createElement("button");
        cBtn.textContent = "Connect";
        cBtn.onclick = () => connectPeer(p);
        const dBtn = document.createElement("button");
        dBtn.textContent = "×";
        dBtn.onclick = () => removePeer(p.host_id);
        btns.append(cBtn, dBtn);
        div.append(span, btns);
        peersList.append(div);
      }
    }

    function sendEnv(msgType, payload) {
      if (!ws || ws.readyState !== 1 || !activePeer) return;
      ws.send(JSON.stringify({
        msg_type: msgType,
        sender_id: clientId,
        target_id: activePeer.host_id,
        payload,
      }));
    }

    function connectPeer(peer) {
      if (ws) { try { ws.close(); } catch {} ws = null; }
      activePeer = peer;
      renderPeers();
      const relay = (peer.relay_url || RELAY_URL).replace(/\/$/, "");
      setStatus(`Connecting to ${peer.host_name || peer.host_id}...`);
      ws = new WebSocket(`${relay}/ws/${encodeURIComponent(clientId)}`);
      ws.onopen = () => {
        ws.send(JSON.stringify({
          msg_type: "auth",
          sender_id: clientId,
          target_id: "relay",
          payload: { token: peer.token },
        }));
      };
      ws.onmessage = (ev) => {
        let msg;
        try { msg = JSON.parse(ev.data); } catch { return; }
        const t = msg.msg_type;
        const p = msg.payload || {};
        if (t === "auth_ok") {
          setStatus(`Connected: ${peer.host_name || peer.host_id}`, true);
          sendEnv("stream_control", { paused: false });
          sendEnv("list_apps", { refresh: false });
        } else if (t === "frame" && p.data_b64) {
          placeholderTxt.style.display = "none";
          screenImg.style.display = "block";
          const mime = (p.data_b64.startsWith("iVBOR")) ? "image/png" : "image/jpeg";
          screenImg.src = `data:${mime};base64,${p.data_b64}`;
        } else if (t === "apps_list") {
          renderApps(p.apps || []);
        } else if (t === "task_update" && (p.message || p.status)) {
          setStatus(`Remote: ${p.message || p.status}`, true);
        }
      };
      ws.onclose = () => setStatus("Disconnected");
      ws.onerror = () => setStatus("Connection error");
    }

    function renderApps(apps) {
      appsList.innerHTML = "";
      for (const a of apps.slice(0, 60)) {
        const b = document.createElement("button");
        b.textContent = a.name || a.app_id;
        b.style.textAlign = "left";
        b.style.fontSize = "12px";
        b.onclick = () => sendEnv("launch_app", { app_id: a.app_id });
        appsList.append(b);
      }
    }

    async function pairWithCode() {
      const code = codeInput.value.trim().toUpperCase();
      if (code.length < 4) return setStatus("Enter 6-digit Pairing Code");
      pairBtn.disabled = true;
      setStatus(`Looking up code ${code}...`);
      const sender = "pair-" + Math.random().toString(36).slice(2, 8);
      const target = "code-" + code.toLowerCase();
      const lws = new WebSocket(`${RELAY_URL}/ws/${sender}`);
      const timer = setTimeout(() => { try { lws.close(); } catch {} pairBtn.disabled = false; setStatus("Code not found or offline"); }, 8000);
      lws.onopen = () => lws.send(JSON.stringify({ msg_type: "auth", sender_id: sender, target_id: "relay", payload: { token: sender } }));
      lws.onmessage = (ev) => {
        const m = JSON.parse(ev.data);
        if (m.msg_type === "auth_ok") {
          lws.send(JSON.stringify({ msg_type: "pair_lookup", sender_id: sender, target_id: target, payload: { code } }));
        } else if (m.msg_type === "pair_info") {
          clearTimeout(timer);
          lws.close();
          pairBtn.disabled = false;
          codeInput.value = "";
          const info = m.payload || {};
          const peer = {
            host_id: info.host_id,
            host_name: info.host_name || info.host_id,
            relay_url: info.relay_url || RELAY_URL,
            token: info.token || ("paired-" + code),
          };
          savePeer(peer);
          connectPeer(peer);
        }
      };
      lws.onerror = () => { clearTimeout(timer); pairBtn.disabled = false; setStatus("Relay connection failed"); };
    }

    function mapImgCoords(ev) {
      const r = screenImg.getBoundingClientRect();
      if (!r.width || !r.height) return { x: 0.5, y: 0.5 };
      return {
        x: Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)),
        y: Math.max(0, Math.min(1, (ev.clientY - r.top) / r.height)),
      };
    }

    function btnName(b) { return b === 2 ? "right" : (b === 1 ? "middle" : "left"); }

    screenImg.addEventListener("contextmenu", e => e.preventDefault());
    screenImg.addEventListener("mousemove", e => {
      const now = performance.now();
      if (now - lastMoveTs < 40) return;
      lastMoveTs = now;
      const { x, y } = mapImgCoords(e);
      sendEnv("input", { event_type: "pointer_move", x, y });
    });
    screenImg.addEventListener("mousedown", e => {
      screenBox.focus();
      const { x, y } = mapImgCoords(e);
      sendEnv("input", { event_type: "mouse_down", x, y, button: btnName(e.button) });
    });
    screenImg.addEventListener("mouseup", e => {
      const { x, y } = mapImgCoords(e);
      sendEnv("input", { event_type: "mouse_up", x, y, button: btnName(e.button) });
    });
    screenImg.addEventListener("dblclick", e => {
      const { x, y } = mapImgCoords(e);
      sendEnv("input", { event_type: "mouse_click", x, y, button: "left" });
      sendEnv("input", { event_type: "mouse_click", x, y, button: "left" });
    });
    screenBox.addEventListener("wheel", e => {
      e.preventDefault();
      sendEnv("input", { event_type: "mouse_scroll", delta_y: e.deltaY < 0 ? 120 : -120 });
    }, { passive: false });

    const SPECIAL_KEYS = {
      Enter: "enter", Backspace: "backspace", Tab: "tab", Escape: "esc",
      Delete: "delete", Home: "home", End: "end", PageUp: "page_up", PageDown: "page_down",
      ArrowLeft: "left", ArrowUp: "up", ArrowRight: "right", ArrowDown: "down",
    };
    screenBox.addEventListener("keydown", e => {
      e.preventDefault();
      const mods = [];
      if (e.ctrlKey) mods.push("ctrl");
      if (e.altKey) mods.push("alt");
      if (e.shiftKey) mods.push("shift");
      const sp = SPECIAL_KEYS[e.key] || (/^F([1-9]|1[0-2])$/.test(e.key) ? e.key.toLowerCase() : null);
      if (sp) {
        const spec = [...mods, sp].join("+");
        sendEnv("input", { event_type: "key_down", key: spec });
        sendEnv("input", { event_type: "key_up", key: spec });
        return;
      }
      if (mods.length && e.key.length === 1) {
        const spec = [...mods, e.key.toLowerCase()].join("+");
        sendEnv("input", { event_type: "key_down", key: spec });
        sendEnv("input", { event_type: "key_up", key: spec });
        return;
      }
      if (e.key.length === 1) {
        sendEnv("input", { event_type: "key_text", text: e.key });
      }
    });

    pairBtn.onclick = pairWithCode;
    codeInput.addEventListener("keydown", e => { if (e.key === "Enter") pairWithCode(); });
    document.getElementById("refreshAppsBtn").onclick = () => sendEnv("list_apps", { refresh: true });
    document.getElementById("runCmdBtn").onclick = () => {
      const t = cmdInput.value.trim();
      if (!t) return;
      sendEnv("voice_command", { request_id: "web-" + Date.now(), transcript: t, push_to_talk_confirmed: true });
      cmdInput.value = "";
    };
    cmdInput.addEventListener("keydown", e => { if (e.key === "Enter") document.getElementById("runCmdBtn").click(); });
    document.getElementById("sendTypeBtn").onclick = () => {
      const t = typeInput.value;
      if (!t) return;
      sendEnv("input", { event_type: "key_text", text: t });
      typeInput.value = "";
    };
    document.getElementById("fsBtn").onclick = () => {
      if (!document.fullscreenElement) screenBox.requestFullscreen?.();
      else document.exitFullscreen?.();
    };
    document.querySelectorAll("#keyShortcutBtns button").forEach(b => {
      b.onclick = () => {
        const k = b.dataset.key;
        sendEnv("input", { event_type: "key_down", key: k });
        sendEnv("input", { event_type: "key_up", key: k });
      };
    });

    renderPeers();
    const saved = loadPeers();
    if (saved.length) connectPeer(saved[0]);
  </script>
</body>
</html>
"""
