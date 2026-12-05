// The live state from /ws/state, reconnecting when the connection drops (ADR-0013). A
// state older than STALE_MS, or any state while disconnected, is marked stale.
import type { StateMessage } from "./types";

export const STALE_MS = 2000;
const RETRY_MS = [500, 1000, 2000, 5000];

type SocketFactory = (url: string) => WebSocket;

export class Live {
  state = $state<StateMessage | null>(null);
  connected = $state(false);
  receivedAt = $state(0);
  now = $state(Date.now());
  attempts = $state(0);
  stale = $derived(!this.connected || this.state === null || this.now - this.receivedAt > STALE_MS);

  private socket: WebSocket | null = null;
  private retry: ReturnType<typeof setTimeout> | null = null;
  private clock: ReturnType<typeof setInterval> | null = null;
  private closed = false;

  constructor(
    private readonly url: () => string,
    private readonly open: SocketFactory = (url) => new WebSocket(url),
  ) {}

  start(): void {
    this.closed = false;
    this.clock = setInterval(() => {
      this.now = Date.now();
    }, 500);
    this.connect();
  }

  stop(): void {
    this.closed = true;
    if (this.retry) clearTimeout(this.retry);
    if (this.clock) clearInterval(this.clock);
    this.socket?.close();
    this.socket = null;
    this.connected = false;
  }

  private connect(): void {
    const socket = this.open(this.url());
    this.socket = socket;
    socket.onopen = () => {
      this.connected = true;
      this.attempts = 0;
    };
    socket.onmessage = (event: MessageEvent) => {
      this.state = JSON.parse(String(event.data)) as StateMessage;
      this.receivedAt = Date.now();
      this.now = this.receivedAt;
    };
    socket.onclose = () => {
      this.connected = false;
      if (this.closed) return;
      const delay = RETRY_MS[Math.min(this.attempts, RETRY_MS.length - 1)];
      this.attempts += 1;
      this.retry = setTimeout(() => this.connect(), delay);
    };
  }
}
