// The access token: from the ?token= link pooltrace serve prints, or typed in on Connect.
// Kept in the browser's local storage and removed from the address bar (ADR-0013).

const KEY = "pooltrace.token";

/** The token in the address (?token=), removed from it so it is not bookmarked or shared. */
export function takeTokenFromUrl(location: Location, history: History): string | null {
  const params = new URLSearchParams(location.search);
  const token = params.get("token");
  if (token === null) return null;
  params.delete("token");
  const query = params.toString();
  history.replaceState(null, "", `${location.pathname}${query ? `?${query}` : ""}${location.hash}`);
  return token;
}

export function loadToken(storage: Storage): string | null {
  try {
    return storage.getItem(KEY);
  } catch {
    return null;
  }
}

export function saveToken(storage: Storage, token: string): void {
  try {
    storage.setItem(KEY, token);
  } catch {
    // Private windows may refuse storage; the token then lasts for this page only.
  }
}

export function clearToken(storage: Storage): void {
  try {
    storage.removeItem(KEY);
  } catch {
    // Nothing stored.
  }
}
