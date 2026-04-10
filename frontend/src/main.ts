import { createOrb, type OrbState } from "./orb.js";
import { createSocket } from "./ws.js";
import { VoiceInput, AudioPlayer } from "./voice.js";
import { createSettingsPanel, checkFirstTimeSetup } from "./settings.js";

type State = "idle" | "listening" | "thinking" | "speaking";

// ── DOM refs ──────────────────────────────────────────────────────────────────
const canvas      = document.getElementById("orb-canvas") as HTMLCanvasElement;
const statusText  = document.getElementById("status-text")!;
const errorText   = document.getElementById("error-text")!;
const btnMute     = document.getElementById("btn-mute")!;
const btnMenu     = document.getElementById("btn-menu")!;
const menuDropdown = document.getElementById("menu-dropdown")!;
const btnSettings = document.getElementById("btn-settings")!;
const btnRestart  = document.getElementById("btn-restart")!;
const btnFixSelf  = document.getElementById("btn-fix-self")!;

// ── State ─────────────────────────────────────────────────────────────────────
let appState: State = "idle";
let isMuted = false;
let hasEverConnected = false;

// ── Init ──────────────────────────────────────────────────────────────────────
const orb = createOrb(canvas);
const wsProto = window.location.protocol === "https:" ? "wss:" : "ws:";
const socket = createSocket(`${wsProto}//${window.location.host}/ws/voice`);
const audioPlayer = new AudioPlayer();
const voiceInput = new VoiceInput();
const settings = createSettingsPanel();

orb.setAnalyser(audioPlayer.getAnalyser());

// ── State machine ─────────────────────────────────────────────────────────────
function transition(newState: State) {
  if (newState === appState) return;
  appState = newState;
  orb.setState(newState as OrbState);

  switch (newState) {
    case "idle":
      statusText.textContent = "";
      setTimeout(() => {
        if (appState === "idle") voiceInput.resume();
      }, 800); // echo dissipation delay
      break;

    case "listening":
      statusText.textContent = "";
      voiceInput.resume();
      break;

    case "thinking":
      statusText.textContent = "";
      voiceInput.pause();
      break;

    case "speaking":
      statusText.textContent = "";
      voiceInput.pause();
      break;
  }
}

// ── Voice input ───────────────────────────────────────────────────────────────
voiceInput.onTranscript((text) => {
  if (isMuted) return;
  audioPlayer.stop();
  socket.send({ type: "transcript", text, isFinal: true });
  transition("thinking");
});

voiceInput.onError((msg) => {
  showError(msg);
});

// ── Audio playback ────────────────────────────────────────────────────────────
audioPlayer.onFinished(() => {
  transition("idle");
});

// ── WebSocket messages ────────────────────────────────────────────────────────
socket.onMessage((msg) => {
  const type = msg.type as string;

  if (type === "audio") {
    if (msg.data) {
      transition("speaking");
      audioPlayer.enqueue(msg.data as string);
    } else {
      transition("idle");
    }
    if (msg.text) {
      statusText.textContent = (msg.text as string).substring(0, 120);
    }
  }

  if (type === "status") {
    const s = msg.state as string;
    if (s === "thinking") transition("thinking");
    else if (s === "working") {
      transition("thinking");
      statusText.textContent = "";
    }
    else if (s === "idle" && appState !== "speaking") {
      transition("idle");
    }
  }

  if (type === "text") {
    statusText.textContent = (msg.text as string).substring(0, 120);
    transition("idle");
  }

  if (type === "task_complete") {
    showToast(`✓ ${msg.name as string} done`);
  }

  if (type === "action_queued") {
    showToast(`→ ${msg.action as string}: ${msg.target as string}`);
  }

  if (type === "tts_fallback") {
    showToast(msg.message as string, 4000);
  }
});

// ── Connection change ─────────────────────────────────────────────────────────
socket.onConnectionChange((connected) => {
  if (connected) {
    if (hasEverConnected) {
      showToast("✓ reconnected");
    }
    hasEverConnected = true;
    voiceInput.resume();
    transition("listening");
  } else if (hasEverConnected) {
    showToast("reconnecting to JARVIS…");
    voiceInput.stop();
    transition("idle");
  }
});

// ── Controls ──────────────────────────────────────────────────────────────────
btnMute.addEventListener("click", () => {
  isMuted = !isMuted;
  btnMute.classList.toggle("muted", isMuted);
  if (isMuted) voiceInput.pause();
  else voiceInput.resume();
});

btnMenu.addEventListener("click", (e) => {
  e.stopPropagation();
  const visible = menuDropdown.style.display !== "none";
  menuDropdown.style.display = visible ? "none" : "block";
});

document.addEventListener("click", () => {
  menuDropdown.style.display = "none";
});

menuDropdown.addEventListener("click", (e) => e.stopPropagation());

btnSettings.addEventListener("click", () => {
  menuDropdown.style.display = "none";
  settings.open();
});

btnRestart.addEventListener("click", async () => {
  menuDropdown.style.display = "none";
  await fetch("/api/restart", { method: "POST" });
  setTimeout(() => location.reload(), 4000);
});

btnFixSelf.addEventListener("click", () => {
  menuDropdown.style.display = "none";
  socket.send({ type: "fix_self" });
});

// ── Helpers ───────────────────────────────────────────────────────────────────
function showError(msg: string, duration = 4000) {
  errorText.textContent = msg;
  errorText.classList.add("visible");
  setTimeout(() => errorText.classList.remove("visible"), duration);
}

function showToast(msg: string, duration = 4000) {
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.textContent = msg;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), duration);
}

// ── Startup — show unlock overlay immediately so greeting plays on connect ────
audioPlayer.showUnlockOverlay();

setTimeout(() => {
  voiceInput.start();
  transition("listening");
}, 1000);

setTimeout(() => {
  checkFirstTimeSetup(() => settings.open());
}, 2000);
