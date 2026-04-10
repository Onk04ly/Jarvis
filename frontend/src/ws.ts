export interface JarvisSocket {
  send(data: Record<string, unknown>): void;
  onMessage(handler: (msg: Record<string, unknown>) => void): void;
  onConnectionChange(handler: (connected: boolean) => void): void;
  close(): void;
  isConnected(): boolean;
}

export function createSocket(url: string): JarvisSocket {
  let ws: WebSocket | null = null;
  let connected = false;
  let reconnectDelay = 1000;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let closed = false;

  const messageHandlers: ((msg: Record<string, unknown>) => void)[] = [];
  const connHandlers: ((c: boolean) => void)[] = [];

  function notifyConn(state: boolean) {
    if (state === connected) return;
    connected = state;
    connHandlers.forEach(h => h(state));
  }

  function connect() {
    if (closed) return;
    ws = new WebSocket(url);

    ws.onopen = () => {
      reconnectDelay = 1000;
      notifyConn(true);
    };

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data as string) as Record<string, unknown>;
        messageHandlers.forEach(h => h(msg));
      } catch {
        // ignore malformed
      }
    };

    ws.onclose = () => {
      notifyConn(false);
      if (!closed) {
        reconnectTimer = setTimeout(() => {
          reconnectDelay = Math.min(reconnectDelay * 2, 30000);
          connect();
        }, reconnectDelay);
      }
    };

    ws.onerror = () => {
      ws?.close();
    };
  }

  connect();

  return {
    send(data) {
      if (ws?.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(data));
      }
    },
    onMessage(handler) { messageHandlers.push(handler); },
    onConnectionChange(handler) { connHandlers.push(handler); },
    close() {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      ws?.close();
    },
    isConnected() { return connected; },
  };
}
