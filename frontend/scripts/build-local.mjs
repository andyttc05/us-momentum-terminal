// Build the loopback application with the same shared pages as the hosted site.
import { cp, mkdtemp, rm } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { build } from "vite";

const frontend = fileURLToPath(new URL("../", import.meta.url));
const root = await mkdtemp(join(frontend, ".local-build-"));
try {
  await cp(join(frontend, "index.html"), join(root, "index.html"));
  await cp(join(frontend, "src"), join(root, "src"), { recursive: true });
  await cp(join(frontend, "local"), join(root, "src"), { recursive: true });
  await build({
    root,
    configFile: false,
    publicDir: false,
    plugins: [react()],
    build: { outDir: join(frontend, "standalone"), emptyOutDir: true },
  });
} finally {
  await rm(root, { recursive: true, force: true });
}
