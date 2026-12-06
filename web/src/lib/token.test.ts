import { describe, expect, it, vi } from "vitest";
import { clearToken, loadToken, saveToken, takeTokenFromUrl } from "./token";

describe("token", () => {
  it("takes the token from the address and removes it", () => {
    const replaceState = vi.fn();
    const location = { search: "?token=abc&x=1", pathname: "/", hash: "#/play" } as Location;
    expect(takeTokenFromUrl(location, { replaceState } as unknown as History)).toBe("abc");
    expect(replaceState).toHaveBeenCalledWith(null, "", "/?x=1#/play");
  });

  it("leaves an address without a token alone", () => {
    const replaceState = vi.fn();
    const location = { search: "", pathname: "/", hash: "" } as Location;
    expect(takeTokenFromUrl(location, { replaceState } as unknown as History)).toBeNull();
    expect(replaceState).not.toHaveBeenCalled();
  });

  it("stores, loads and clears the token", () => {
    saveToken(localStorage, "secret");
    expect(loadToken(localStorage)).toBe("secret");
    clearToken(localStorage);
    expect(loadToken(localStorage)).toBeNull();
  });
});
