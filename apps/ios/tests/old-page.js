import { cpSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = (path) => fileURLToPath(new URL(path, import.meta.url));

export async function loadOldPage() {
  const folder = mkdtempSync(join(tmpdir(), "old-page-"));
  try {
    cpSync(here("../js"), join(folder, "js"), { recursive: true });
    cpSync(here("fixtures/old-page"), join(folder, "js"), { recursive: true });
    cpSync(here("../package.json"), join(folder, "package.json"));
    return await import(pathToFileURL(join(folder, "js", "chat.js")).href);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
}
