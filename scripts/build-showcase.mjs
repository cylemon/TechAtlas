/**
 * Assemble the static GitHub Pages artifact:
 *   /            -> showcase landing page
 *   /demo/       -> interactive prototype
 */
import { cp, mkdir, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outDir = path.join(root, "_site");

await rm(outDir, { recursive: true, force: true });
await mkdir(path.join(outDir, "demo"), { recursive: true });

await cp(path.join(root, "showcase"), outDir, { recursive: true });

const demoFiles = ["index.html", "mock-data.js"];
for (const file of demoFiles) {
  await cp(path.join(root, "prototype", file), path.join(outDir, "demo", file));
}
await cp(
  path.join(root, "prototype", "vendor"),
  path.join(outDir, "demo", "vendor"),
  { recursive: true },
);
await writeFile(path.join(outDir, ".nojekyll"), "");

console.log(`Built static showcase at ${outDir}`);
