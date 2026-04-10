// VoiceInput — Web Speech API
export class VoiceInput {
  private recognition: SpeechRecognition | null = null;
  private shouldListen = false;
  private paused = false;
  private _onTranscript: ((text: string) => void) | null = null;
  private _onError: ((msg: string) => void) | null = null;

  constructor() {
    const SR = (window as unknown as Record<string, unknown>).SpeechRecognition
      || (window as unknown as Record<string, unknown>).webkitSpeechRecognition;
    if (!SR) return;

    this.recognition = new (SR as typeof SpeechRecognition)();
    this.recognition.continuous = true;
    this.recognition.interimResults = true;
    this.recognition.lang = "en-US";

    this.recognition.onresult = (event) => {
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i];
        if (result.isFinal) {
          const text = result[0].transcript.trim();
          if (text && this._onTranscript) {
            this._onTranscript(text);
          }
        }
      }
    };

    this.recognition.onend = () => {
      if (this.shouldListen && !this.paused) {
        try { this.recognition?.start(); } catch { /* already started */ }
      }
    };

    this.recognition.onerror = (event) => {
      if (event.error === "not-allowed") {
        this._onError?.("Microphone access denied.");
      }
      // "no-speech" and "aborted" are ignorable
    };
  }

  onTranscript(cb: (text: string) => void) { this._onTranscript = cb; }
  onError(cb: (msg: string) => void) { this._onError = cb; }

  start() {
    this.shouldListen = true;
    this.paused = false;
    try { this.recognition?.start(); } catch { /* already started */ }
  }

  stop() {
    this.shouldListen = false;
    this.paused = false;
    this.recognition?.stop();
  }

  pause() {
    // CRITICAL: use abort(), NOT stop()
    // stop() flushes buffered audio (causes echo); abort() discards it immediately
    this.paused = true;
    this.recognition?.abort();
  }

  resume() {
    if (!this.shouldListen) return;
    this.paused = false;
    try { this.recognition?.start(); } catch { /* already started */ }
  }

  isAvailable() { return this.recognition !== null; }
}


// AudioPlayer — Web Audio API queue-based playback
export class AudioPlayer {
  private audioCtx: AudioContext;
  private analyser: AnalyserNode;
  private queue: ArrayBuffer[] = [];
  private playing = false;
  private currentSource: AudioBufferSourceNode | null = null;
  private _onFinished: (() => void) | null = null;

  constructor() {
    this.audioCtx = new AudioContext();
    this.analyser = this.audioCtx.createAnalyser();
    this.analyser.fftSize = 256;
    this.analyser.smoothingTimeConstant = 0.8;
    this.analyser.connect(this.audioCtx.destination);
  }

  getAnalyser(): AnalyserNode { return this.analyser; }

  onFinished(cb: () => void) { this._onFinished = cb; }

  async ensureUnlocked(): Promise<boolean> {
    if (this.audioCtx.state === "running") return true;
    try {
      await this.audioCtx.resume();
      return this.audioCtx.state === "running";
    } catch {
      return false;
    }
  }

  showUnlockOverlay() {
    if (this.audioCtx.state === "running") return; // already unlocked
    if (document.getElementById("unlock-overlay")) return; // already showing
    this._showUnlockOverlay();
  }

  private _showUnlockOverlay() {
    const overlay = document.createElement("div");
    overlay.id = "unlock-overlay";
    overlay.innerHTML = `
      <h1>CLICK TO ENABLE AUDIO</h1>
      <p>Chrome requires one click before I can speak, sir.</p>
    `;
    overlay.onclick = async () => {
      await this.audioCtx.resume();
      overlay.remove();
      this._playNext();
    };
    document.body.appendChild(overlay);

    // Also unlock on any interaction
    const unlock = async () => {
      if (this.audioCtx.state === "suspended") {
        await this.audioCtx.resume();
      }
      document.getElementById("unlock-overlay")?.remove();
      document.removeEventListener("keydown", unlock);
      document.removeEventListener("touchstart", unlock);
    };
    document.addEventListener("keydown", unlock);
    document.addEventListener("touchstart", unlock);
  }

  enqueue(base64: string) {
    const binary = atob(base64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    this.queue.push(bytes.buffer);
    if (!this.playing) this._playNext();
  }

  private async _playNext() {
    if (this.queue.length === 0) {
      this.playing = false;
      this._onFinished?.();
      return;
    }

    this.playing = true;

    if (this.audioCtx.state === "suspended") {
      await this.audioCtx.resume();
    }

    const buffer = this.queue.shift()!;
    try {
      const audioBuffer = await this.audioCtx.decodeAudioData(buffer);
      const source = this.audioCtx.createBufferSource();
      source.buffer = audioBuffer;
      source.connect(this.analyser);
      this.currentSource = source;
      source.onended = () => {
        this.currentSource = null;
        this._playNext();
      };
      source.start();
    } catch {
      this._playNext();
    }
  }

  stop() {
    this.queue = [];
    this.playing = false;
    if (this.currentSource) {
      try { this.currentSource.stop(); } catch { /* already stopped */ }
      this.currentSource = null;
    }
  }
}
