import type { LiveEvent, Snapshot } from "../types";
import { storedApiKey } from "./api";

type SnapshotHandler = (snapshot: Snapshot) => void;
type EventHandler = (event: LiveEvent) => void;
type StatusHandler = (connected: boolean) => void;

export class LiveSocket {
  private ws: WebSocket | null = null;
  private reconnectTimer: number | null = null;
  private manuallyClosed = false;
  private onSnapshot: SnapshotHandler;
  private onEvent: EventHandler;
  private onStatus: StatusHandler;

  constructor(handlers: {
    onSnapshot: SnapshotHandler;
    onEvent: EventHandler;
    onStatus: StatusHandler;
  }) {
    this.onSnapshot = handlers.onSnapshot;
    this.onEvent = handlers.onEvent;
    this.onStatus = handlers.onStatus;
  }

  connect(): void {
    this.manuallyClosed = false;
    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    const key = storedApiKey();
    const url = `${protocol}://${window.location.host}/api/ws${key ? `?api_key=${encodeURIComponent(key)}` : ""}`;
    try {
      this.ws = new WebSocket(url);
    } catch {
      this.scheduleReconnect();
      return;
    }
    this.ws.onopen = () => {
      this.onStatus(true);
      this.ws?.send("ping");
    };
    this.ws.onmessage = (message) => {
      let payload: { type: string; data?: unknown };
      try {
        payload = JSON.parse(message.data as string);
      } catch {
        return;
      }
      if (payload.type === "snapshot" && payload.data) {
        this.onSnapshot(payload.data as Snapshot);
      } else if (payload.type === "pong") {
        return;
      } else {
        this.onEvent(payload as LiveEvent);
      }
    };
    this.ws.onclose = () => {
      this.onStatus(false);
      if (!this.manuallyClosed) this.scheduleReconnect();
    };
    this.ws.onerror = () => {
      this.onStatus(false);
    };
  }

  private scheduleReconnect(): void {
    if (this.reconnectTimer !== null) return;
    this.reconnectTimer = window.setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, 2500);
  }

  close(): void {
    this.manuallyClosed = true;
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.ws?.close();
  }
}
