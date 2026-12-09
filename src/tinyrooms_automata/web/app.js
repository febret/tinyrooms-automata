const state = {
  bots: new Map(),
  selectedId: null,
  activeFile: "SOUL.md",
  config: null,
};

const $ = (id) => document.getElementById(id);

async function api(method, path, body = null) {
  const opts = { method, headers: { "Content-Type": "application/json" } };
  if (body !== null) opts.body = JSON.stringify(body);
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function renderBotList() {
  const list = $("bot-list");
  const bots = Array.from(state.bots.values()).sort((a, b) => a.id.localeCompare(b.id));
  $("bot-count").textContent = String(bots.length);
  list.innerHTML = bots
    .map((b) => {
      const active = b.id === state.selectedId ? "active" : "";
      return `
        <div class="bot-card ${active}" data-id="${escapeHtml(b.id)}">
          <div class="bot-card-top">
            <span class="bot-card-name">${escapeHtml(b.display_name || b.id)}</span>
            <span class="badge ${escapeHtml(b.status)}">${escapeHtml(b.status)}</span>
          </div>
          <div class="bot-card-meta">@${escapeHtml(b.username)} · ${escapeHtml(b.room_label || b.instance)}</div>
        </div>
      `;
    })
    .join("");

  list.querySelectorAll(".bot-card").forEach((el) => {
    el.addEventListener("click", () => selectBot(el.dataset.id));
  });
}

function renderRoomPanel(roomState) {
  const panel = $("room-panel");
  if (!roomState || !roomState.room_id) {
    panel.innerHTML = `<div class="meta">Not in a room yet.</div>`;
    return;
  }
  const c = roomState.counters || {};
  const occ = (roomState.occupants || []).map((o) => `@${o.username}`).join(", ") || "none";
  const npcs = (roomState.npcs || []).map((n) => n.label).join(", ") || "none";
  const exits = (roomState.exits || [])
    .map((e) => `${escapeHtml(e.label || e.id)} (<code>@way:${escapeHtml(e.id)}</code>)`)
    .join(", ") || "none";
  const props = (roomState.props || [])
    .slice(0, 12)
    .map((p) => {
      const actions = (p.actions || []).length ? ` · ${p.actions.map(escapeHtml).join(", ")}` : "";
      return `<li>${escapeHtml(p.label)} <code>@prop:${escapeHtml(p.id)}</code>`
        + (p.behavior ? ` <span class="meta">[${escapeHtml(p.behavior)}]</span>` : "")
        + actions + `</li>`;
    })
    .join("");
  const cards = (roomState.room_cards || [])
    .slice(0, 8)
    .map((card) => `${escapeHtml(card.label)} x${card.quantity}`)
    .join(", ") || "none";
  const inventory = (roomState.inventory || [])
    .slice(0, 8)
    .map((stack) => `${escapeHtml(stack.label)} x${stack.quantity}${stack.equipped ? " [E]" : ""}`)
    .join(", ") || "none";
  const activities = Object.entries(roomState.activities || {})
    .map(([kind, activity]) => {
      const state = activity.state ? ` (${escapeHtml(String(activity.state.phase || activity.state.status || ""))})` : "";
      return `${escapeHtml(kind)}${state}`;
    })
    .join(", ") || "none";

  panel.innerHTML = `
    <h4>${escapeHtml(roomState.room_label || roomState.room_id)}</h4>
    <div class="meta">${escapeHtml(roomState.room_description || "")}</div>
    <div class="stat-row">
      <span class="stat-pill">Energy: ${c.energy ?? "?"}/${c.max_energy ?? "?"}</span>
      <span class="stat-pill">Health: ${c.health ?? "?"}</span>
      <span class="stat-pill">Bops: ${c.bops ?? 0}</span>
    </div>
    <div><strong>Players:</strong> ${escapeHtml(occ)}</div>
    <div><strong>NPCs:</strong> ${escapeHtml(npcs)}</div>
    <div><strong>Exits:</strong> ${exits}</div>
    <div><strong>Activities:</strong> ${escapeHtml(activities)}</div>
    <div><strong>Floor cards:</strong> ${escapeHtml(cards)}</div>
    <div><strong>Inventory:</strong> ${escapeHtml(inventory)}</div>
    ${props ? `<div><strong>Props:</strong><ul class="room-props">${props}</ul></div>` : ""}
    <div class="meta" style="margin-top:6px;">
      Tasks: ${roomState.tasks_active ?? 0} active · Dialog: ${roomState.dialog ? "open" : "none"} ·
      Known rooms: ${roomState.known_rooms_count ?? 0} · Worlds: ${roomState.known_worlds_count ?? 0}
    </div>
  `;
}

function appendTimelineEntry(entry) {
  const box = $("timeline");
  const div = document.createElement("div");
  div.className = "log-line";
  const time = (entry.at || "").slice(11, 19);
  div.innerHTML =
    `<span class="log-time">${escapeHtml(time)}</span>` +
    `<span class="log-kind ${escapeHtml(entry.kind)}">[${escapeHtml(entry.kind)}]</span>` +
    `<span>${escapeHtml(entry.message)}</span>`;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

function updateDetailHeader(bot) {
  $("detail-name").textContent = `${bot.display_name || bot.id} (@${bot.username})`;
  const err = bot.last_error ? ` · Error: ${bot.last_error}` : "";
  $("detail-sub").textContent =
    `Status: ${bot.status} · Instance: ${bot.instance} · Model: ${bot.model} · Turns: ${bot.turns_completed}${err}`;
}

async function selectBot(botId) {
  state.selectedId = botId;
  renderBotList();
  $("empty-state").classList.add("hidden");
  $("bot-detail").classList.remove("hidden");

  const data = await api("GET", `/api/bots/${encodeURIComponent(botId)}`);
  state.bots.set(botId, data.bot);
  updateDetailHeader(data.bot);
  renderRoomPanel(data.state);

  const box = $("timeline");
  box.innerHTML = "";
  (data.timeline || []).forEach(appendTimelineEntry);

  await loadActiveFile();
}

async function loadActiveFile() {
  if (!state.selectedId) return;
  $("save-status").textContent = "Loading...";
  const data = await api(
    "GET",
    `/api/bots/${encodeURIComponent(state.selectedId)}/files/${encodeURIComponent(state.activeFile)}`
  );
  $("file-editor").value = data.content || "";
  $("save-status").textContent = "";
}

async function init() {
  try {
    const [health, cfg] = await Promise.all([api("GET", "/api/health"), api("GET", "/api/config")]);
    state.config = cfg;
    $("daemon-dot").classList.add("ok");
    $("daemon-meta").textContent =
      `Default: ${health.default_instance} · Model: ${health.default_model} · API Key: ${health.has_api_key ? "OK" : "MISSING"}`;

    const sel = $("instance-select");
    sel.innerHTML = Object.keys(cfg.instances || {})
      .map((name) => `<option value="${escapeHtml(name)}" ${name === cfg.default_instance ? "selected" : ""}>${escapeHtml(name)}</option>`)
      .join("");
  } catch (err) {
    $("daemon-dot").classList.add("err");
    $("daemon-meta").textContent = `Error: ${err.message}`;
  }

  connectWs();
}

function connectWs() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${location.host}/api/ws/events`);
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "fleet.init") {
      state.bots.clear();
      (msg.bots || []).forEach((b) => state.bots.set(b.id, b));
      renderBotList();
    } else if (msg.type === "bot.created" || msg.type === "bot.status") {
      state.bots.set(msg.bot.id, msg.bot);
      renderBotList();
      if (state.selectedId === msg.bot.id) updateDetailHeader(msg.bot);
    } else if (msg.type === "bot.deleted") {
      state.bots.delete(msg.bot_id);
      if (state.selectedId === msg.bot_id) {
        state.selectedId = null;
        $("bot-detail").classList.add("hidden");
        $("empty-state").classList.remove("hidden");
      }
      renderBotList();
    } else if (msg.type === "bot.state" && msg.bot_id === state.selectedId) {
      renderRoomPanel(msg.state);
    } else if (msg.type === "bot.log" && msg.entry && msg.entry.bot_id === state.selectedId) {
      appendTimelineEntry(msg.entry);
    }
  };
  ws.onclose = () => setTimeout(connectWs, 2000);
}

// Button bindings
$("btn-start-all").onclick = () => api("POST", "/api/bots/start-all");
$("btn-stop-all").onclick = () => api("POST", "/api/bots/stop-all");
$("btn-start").onclick = () => state.selectedId && api("POST", `/api/bots/${state.selectedId}/start`);
$("btn-stop").onclick = () => state.selectedId && api("POST", `/api/bots/${state.selectedId}/stop`);
$("btn-restart").onclick = () => state.selectedId && api("POST", `/api/bots/${state.selectedId}/restart`);
$("btn-wake").onclick = () => state.selectedId && api("POST", `/api/bots/${state.selectedId}/wake`, { hint: "Manual wake from Web UI" });
$("btn-delete").onclick = async () => {
  if (!state.selectedId) return;
  if (!confirm(`Delete bot '${state.selectedId}' and its local directory?`)) return;
  await api("DELETE", `/api/bots/${state.selectedId}`);
};

$("cmd-form").onsubmit = async (e) => {
  e.preventDefault();
  const cmd = $("cmd-input").value.trim();
  if (!cmd || !state.selectedId) return;
  $("cmd-input").value = "";
  try {
    await api("POST", `/api/bots/${state.selectedId}/command`, { command: cmd });
  } catch (err) {
    appendTimelineEntry({ at: new Date().toISOString(), kind: "error", message: err.message });
  }
};

$("file-tabs").querySelectorAll(".tab").forEach((tab) => {
  tab.onclick = () => {
    $("file-tabs").querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    state.activeFile = tab.dataset.file;
    loadActiveFile();
  };
});

$("btn-save-file").onclick = async () => {
  if (!state.selectedId) return;
  $("save-status").textContent = "Saving...";
  try {
    const res = await api(
      "PUT",
      `/api/bots/${encodeURIComponent(state.selectedId)}/files/${encodeURIComponent(state.activeFile)}`,
      { content: $("file-editor").value, hot_reload: true }
    );
    $("save-status").textContent = res.ok ? "Saved & hot-reloaded" : `Saved (reload warning: ${res.error})`;
  } catch (err) {
    $("save-status").textContent = `Error: ${err.message}`;
  }
};

// Create modal
const modal = $("create-modal");
$("btn-create").onclick = () => {
  $("create-error").textContent = "";
  modal.showModal();
};
$("btn-cancel-create").onclick = () => modal.close();
$("create-form").onsubmit = async (e) => {
  e.preventDefault();
  $("create-error").textContent = "";
  const fd = new FormData(e.target);
  const payload = {
    bot_id: fd.get("bot_id"),
    display_name: fd.get("display_name") || null,
    instance_name: fd.get("instance_name"),
    passphrase: fd.get("passphrase") || null,
    sticker: fd.get("sticker") || "s1.png",
    model: fd.get("model") || null,
    register_account: fd.get("register_account") === "on",
    auto_start: fd.get("auto_start") === "on",
  };
  try {
    const res = await api("POST", "/api/bots", payload);
    modal.close();
    e.target.reset();
    if (res.bot) selectBot(res.bot.id);
  } catch (err) {
    $("create-error").textContent = err.message;
  }
};

init();
