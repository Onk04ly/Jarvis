// Settings panel — lazy-loaded on first open

interface StatusResponse {
  claude_cli: boolean;
  calendar_available: boolean;
  mail_available: boolean;
  notes_available: boolean;
  server_port: number;
  anthropic_key_set: boolean;
  elevenlabs_key_set: boolean;
  fish_key_set: boolean;
  uptime_seconds: number;
  memory_count: number;
  task_count: number;
}

interface PrefsResponse {
  user_name: string;
  calendar_accounts: string;
}

function dot(ok: boolean | null): string {
  if (ok === null) return `<span class="status-dot dot-yellow"></span>`;
  return ok
    ? `<span class="status-dot dot-green"></span>`
    : `<span class="status-dot dot-red"></span>`;
}

export function createSettingsPanel(): { open(): void; close(): void; isOpen(): boolean } {
  let panel: HTMLDivElement | null = null;
  let _open = false;

  function build() {
    panel = document.createElement("div");
    panel.id = "settings-panel";
    panel.innerHTML = `
      <button class="close-btn" id="settings-close">✕</button>
      <h2>JARVIS Settings</h2>

      <h3>API Keys</h3>
      <label>Groq API Key (free at console.groq.com)</label>
      <input type="password" id="key-anthropic" placeholder="gsk_..." />
      <div style="display:flex;gap:6px;margin-bottom:12px">
        <button class="save-btn" id="save-anthropic">Save</button>
        <button class="save-btn" id="test-anthropic">Test</button>
        <span id="test-anthropic-result" style="font-size:11px;align-self:center;color:rgba(14,165,233,0.5)"></span>
      </div>

      <label>ElevenLabs API Key</label>
      <input type="password" id="key-elevenlabs" placeholder="..." />
      <button class="save-btn" id="save-elevenlabs" style="margin-bottom:12px">Save</button>

      <label>Fish Audio API Key (optional)</label>
      <input type="password" id="key-fish" placeholder="..." />
      <div style="display:flex;gap:6px;margin-bottom:12px">
        <button class="save-btn" id="save-fish">Save</button>
        <button class="save-btn" id="test-fish">Test</button>
        <span id="test-fish-result" style="font-size:11px;align-self:center;color:rgba(14,165,233,0.5)"></span>
      </div>

      <h3>Connection Status</h3>
      <div id="status-dots">Loading...</div>

      <h3>Preferences</h3>
      <label>Your Name</label>
      <input type="text" id="pref-name" placeholder="Tony" />
      <label>Outlook Calendar Accounts (comma-separated)</label>
      <input type="text" id="pref-calendar" placeholder="you@outlook.com" />
      <button class="save-btn" id="save-prefs" style="margin-bottom:12px">Save Preferences</button>

      <h3>System Info</h3>
      <div id="sys-info" style="font-size:12px;color:rgba(14,165,233,0.4);line-height:1.8"></div>
    `;
    document.body.appendChild(panel);

    document.getElementById("settings-close")!.onclick = close;

    document.getElementById("save-anthropic")!.onclick = async () => {
      const val = (document.getElementById("key-anthropic") as HTMLInputElement).value;
      await saveKey("GROQ_API_KEY", val);
    };
    document.getElementById("test-anthropic")!.onclick = async () => {
      const val = (document.getElementById("key-anthropic") as HTMLInputElement).value;
      const el = document.getElementById("test-anthropic-result")!;
      el.textContent = "testing...";
      try {
        const r = await fetch("/api/settings/test-anthropic", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ api_key: val }),
        });
        const data = await r.json() as { valid: boolean };
        el.textContent = data.valid ? "✓ valid" : "✗ invalid";
      } catch { el.textContent = "error"; }
    };

    document.getElementById("save-elevenlabs")!.onclick = async () => {
      const val = (document.getElementById("key-elevenlabs") as HTMLInputElement).value;
      await saveKey("ELEVENLABS_API_KEY", val);
    };

    document.getElementById("save-fish")!.onclick = async () => {
      const val = (document.getElementById("key-fish") as HTMLInputElement).value;
      await saveKey("FISH_API_KEY", val);
    };
    document.getElementById("test-fish")!.onclick = async () => {
      const val = (document.getElementById("key-fish") as HTMLInputElement).value;
      const el = document.getElementById("test-fish-result")!;
      el.textContent = "testing...";
      try {
        const r = await fetch("/api/settings/test-fish", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ api_key: val }),
        });
        const data = await r.json() as { valid: boolean };
        el.textContent = data.valid ? "✓ valid" : "✗ invalid";
      } catch { el.textContent = "error"; }
    };

    document.getElementById("save-prefs")!.onclick = async () => {
      const name = (document.getElementById("pref-name") as HTMLInputElement).value;
      const cal  = (document.getElementById("pref-calendar") as HTMLInputElement).value;
      await fetch("/api/settings/preferences", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_name: name, calendar_accounts: cal }),
      });
    };
  }

  async function saveKey(keyName: string, value: string) {
    if (!value.trim()) return;
    await fetch("/api/settings/keys", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key_name: keyName, key_value: value }),
    });
  }

  async function loadStatus() {
    try {
      const [statusResp, prefsResp] = await Promise.all([
        fetch("/api/settings/status"),
        fetch("/api/settings/preferences"),
      ]);
      const status = await statusResp.json() as StatusResponse;
      const prefs  = await prefsResp.json() as PrefsResponse;

      const dotsEl = document.getElementById("status-dots");
      if (dotsEl) {
        dotsEl.innerHTML = `
          <div class="status-row">${dot(status.claude_cli)} Claude CLI</div>
          <div class="status-row">${dot(status.calendar_available)} Outlook Calendar</div>
          <div class="status-row">${dot(status.mail_available)} Outlook Mail</div>
          <div class="status-row">${dot(status.notes_available)} Notes (SQLite)</div>
          <div class="status-row">${dot(status.anthropic_key_set)} Anthropic Key</div>
          <div class="status-row">${dot(status.elevenlabs_key_set)} ElevenLabs Key</div>
        `;
      }

      const nameInput = document.getElementById("pref-name") as HTMLInputElement;
      const calInput  = document.getElementById("pref-calendar") as HTMLInputElement;
      if (nameInput) nameInput.value = prefs.user_name || "";
      if (calInput)  calInput.value  = prefs.calendar_accounts || "";

      const sysEl = document.getElementById("sys-info");
      if (sysEl) {
        const uptime = status.uptime_seconds;
        const mins = Math.floor(uptime / 60);
        const hrs  = Math.floor(mins / 60);
        sysEl.innerHTML = `
          Memories: ${status.memory_count}<br>
          Open tasks: ${status.task_count}<br>
          Port: ${status.server_port}<br>
          Uptime: ${hrs}h ${mins % 60}m
        `;
      }
    } catch { /* server may not be ready */ }
  }

  function open() {
    if (!panel) build();
    panel!.classList.add("open");
    _open = true;
    loadStatus();
  }

  function close() {
    panel?.classList.remove("open");
    _open = false;
  }

  return { open, close, isOpen: () => _open };
}

export async function checkFirstTimeSetup(openSettings: () => void) {
  try {
    const r = await fetch("/api/settings/status");
    const status = await r.json() as StatusResponse;
    if (!status.anthropic_key_set) {
      openSettings();
    }
  } catch { /* ignore */ }
}
