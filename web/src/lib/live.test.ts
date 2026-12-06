import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { stateMessage } from "./fixtures";
import { Live, STALE_MS } from "./live.svelte";

class FakeSocket {
  static opened: FakeSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: (() => void) | null = null;
  constructor(readonly url: string) {
    FakeSocket.opened.push(this);
  }
  close() {
    this.onclose?.();
  }
  receive(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) } as MessageEvent);
  }
}

describe("Live", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeSocket.opened = [];
  });
  afterEach(() => vi.useRealTimers());

  function start(): Live {
    const live = new Live(
      () => "ws://x/ws/state?token=t",
      (url) => new FakeSocket(url) as unknown as WebSocket,
    );
    live.start();
    return live;
  }

  it("is live while messages arrive", () => {
    const live = start();
    FakeSocket.opened[0].onopen?.();
    FakeSocket.opened[0].receive(stateMessage({ frame: 7 }));
    expect(live.connected).toBe(true);
    expect(live.state?.frame).toBe(7);
    expect(live.stale).toBe(false);
    live.stop();
  });

  it("marks the state stale when messages stop", () => {
    const live = start();
    FakeSocket.opened[0].onopen?.();
    FakeSocket.opened[0].receive(stateMessage());
    vi.advanceTimersByTime(STALE_MS + 600);
    expect(live.stale).toBe(true);
    live.stop();
  });

  it("reconnects after the connection drops, and is stale meanwhile", () => {
    const live = start();
    FakeSocket.opened[0].onopen?.();
    FakeSocket.opened[0].receive(stateMessage());
    FakeSocket.opened[0].close();
    expect(live.connected).toBe(false);
    expect(live.stale).toBe(true);
    vi.advanceTimersByTime(600);
    expect(FakeSocket.opened).toHaveLength(2);
    FakeSocket.opened[1].onopen?.();
    FakeSocket.opened[1].receive(stateMessage({ frame: 8 }));
    expect(live.stale).toBe(false);
    live.stop();
  });
});
