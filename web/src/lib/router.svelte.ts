// Hash routes (ADR-0013): #/play, #/setup/table, #/review/clips, #/jobs/ID, #/status,
// and #/connect to enter another token.

export const SECTIONS = ["play", "setup", "review", "jobs", "status", "connect"] as const;
export type Section = (typeof SECTIONS)[number];

export interface Route {
  section: Section;
  sub: string | null;
}

export function parseHash(hash: string): Route {
  const [section, sub] = hash.replace(/^#\/?/, "").split("/");
  const known = (SECTIONS as readonly string[]).includes(section);
  return { section: known ? (section as Section) : "play", sub: known && sub ? sub : null };
}

export function href(section: Section, sub?: string): string {
  return `#/${section}${sub ? `/${sub}` : ""}`;
}

class Router {
  route = $state<Route>(parseHash(typeof location === "undefined" ? "" : location.hash));

  start(): () => void {
    const update = () => {
      this.route = parseHash(location.hash);
    };
    window.addEventListener("hashchange", update);
    update();
    return () => window.removeEventListener("hashchange", update);
  }

  go(section: Section, sub?: string): void {
    location.hash = href(section, sub);
  }
}

export const router = new Router();
