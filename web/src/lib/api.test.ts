import { describe, expect, it, vi } from "vitest";
import { Api, ApiError, tokenAccepted } from "./api";

function respond(status: number, body: unknown) {
  return vi.fn(async () => new Response(JSON.stringify(body), { status }));
}

describe("Api", () => {
  it("sends the token as a bearer header and JSON bodies", async () => {
    const fetcher = respond(200, { ok: true });
    const api = new Api("t0k", "", fetcher);
    await api.put("/api/settings", { speed_mm_s: 2000 });
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/settings");
    expect(init.method).toBe("PUT");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer t0k");
    expect(init.body).toBe(JSON.stringify({ speed_mm_s: 2000 }));
  });

  it("puts the token in URLs for images and sockets", () => {
    const api = new Api("t0k");
    expect(api.url("/stream/raw.mjpg", { width: 960, fps: undefined })).toBe(
      "/stream/raw.mjpg?width=960&token=t0k",
    );
    const location = { protocol: "http:", host: "pool:8000" } as Location;
    expect(api.socketUrl("/ws/state", location)).toBe("ws://pool:8000/ws/state?token=t0k");
  });

  it("raises the server's detail as an error", async () => {
    const api = new Api("t0k", "", respond(400, { detail: "speed must be 500-6000 mm/s" }));
    await expect(api.put("/api/settings", {})).rejects.toEqual(
      new ApiError(400, "speed must be 500-6000 mm/s"),
    );
  });

  it("tells an accepted token from a refused one", async () => {
    expect(await tokenAccepted(new Api("good", "", respond(200, {})))).toBe(true);
    expect(await tokenAccepted(new Api("bad", "", respond(401, { detail: "no" })))).toBe(false);
    await expect(tokenAccepted(new Api("x", "", respond(500, {})))).rejects.toBeInstanceOf(
      ApiError,
    );
  });
});
