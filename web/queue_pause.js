import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

let paused = false;
let btn = null;
const SETTING_ID = "queue_pause.unload_on_pause";

function unloadOnPause() {
  try { return !!app.ui?.settings?.getSettingValue?.(SETTING_ID, false); } catch { return false; }
}

function render() {
  if (!btn) return;
  btn.textContent = paused ? "▶ Resume queue" : "⏸ Pause queue";
  btn.title = paused
    ? "Queue is held: the current job finishes, nothing else starts until you resume"
    : "Finish the current job, then hold the queue";
  btn.classList.toggle("queue-pause-active", paused);
}

async function toggle() {
  btn.disabled = true;
  try {
    const url = paused ? "/queue_pause/resume" : `/queue_pause/pause${unloadOnPause() ? "?unload=1" : ""}`;
    const r = await api.fetchApi(url, { method: "POST" });
    if (r.ok) {
      const s = await r.json();
      paused = !!s.paused;
    } else {
      console.warn("[queue_pause] request failed", r.status);
    }
  } catch (e) {
    console.warn("[queue_pause] request error", e);
  } finally {
    btn.disabled = false;
    render();
  }
}

function makeButton() {
  const el = document.createElement("button");
  el.id = "queue-pause-button";
  el.className = "comfyui-button queue-pause-button";
  el.style.fontWeight = "600";
  el.addEventListener("click", toggle);
  return el;
}

function mount(el) {
  // Preferred: the new top-bar menu. Fallback: a fixed floating button.
  const group = app.menu?.settingsGroup ?? app.menu?.actionsGroup;
  if (group?.append) {
    group.append(el);
    return;
  }
  Object.assign(el.style, {
    position: "fixed", top: "8px", right: "12px", zIndex: 10000, padding: "6px 10px",
    borderRadius: "6px", border: "1px solid #666", background: "#222", color: "#eee", cursor: "pointer",
  });
  document.body.appendChild(el);
}

function injectStyle() {
  const css = document.createElement("style");
  css.textContent = ".queue-pause-button.queue-pause-active{background:#a33 !important;color:#fff !important;}";
  document.head.appendChild(css);
}

app.registerExtension({
  name: "queue_pause",
  settings: [
    {
      id: SETTING_ID,
      name: "Queue Pause: free VRAM while paused",
      type: "boolean",
      defaultValue: false,
      tooltip: "When you pause, unload models and free GPU memory as soon as the running job finishes. Models reload on resume.",
    },
  ],
  async setup() {
    injectStyle();
    btn = makeButton();
    mount(btn);
    api.addEventListener("queue_pause", (e) => {
      paused = !!e.detail?.paused;
      render();
    });
    const refetch = async () => {
      try {
        const r = await api.fetchApi("/queue_pause/status");
        if (r.ok) paused = !!(await r.json()).paused;
      } catch (e) {
        console.warn("[queue_pause] status fetch failed", e);
      }
      render();
    };
    api.addEventListener("reconnected", refetch);
    await refetch();
  },
});
