// A reviewable snapshot keeps the web build independent of the private notebook directory.
import { readFileSync, writeFileSync, copyFileSync, mkdirSync } from "node:fs";
const handbook = readFileSync("../HANDBOOK.md", "utf8");
const release = readFileSync("../RELEASE.md", "utf8");
writeFileSync("content/handbook.md", handbook);
writeFileSync("content/release.md", release);
mkdirSync("public/examples", { recursive: true });
for (const [, file] of handbook.matchAll(/\]\((examples\/[a-z_\d.-]+)\)/gi)) {
  copyFileSync("../" + file, "public/" + file);
}
