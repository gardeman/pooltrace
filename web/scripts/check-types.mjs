// Fails when src/lib/api-types.ts no longer matches doc/reference/openapi.json (ADR-0013).
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const committed = "src/lib/api-types.ts";
const dir = mkdtempSync(join(tmpdir(), "api-types-"));
const fresh = join(dir, "api-types.ts");
try {
  execFileSync(
    "pnpm",
    ["exec", "openapi-typescript", "../doc/reference/openapi.json", "-o", fresh],
    { stdio: "ignore" },
  );
  execFileSync("pnpm", ["exec", "biome", "format", "--write", fresh], { stdio: "ignore" });
  if (readFileSync(fresh, "utf8") !== readFileSync(committed, "utf8")) {
    console.error(`${committed} is stale: run \`pnpm types\` in web/`);
    process.exit(1);
  }
  console.log(`${committed} matches the OpenAPI schema`);
} finally {
  rmSync(dir, { recursive: true, force: true });
}
