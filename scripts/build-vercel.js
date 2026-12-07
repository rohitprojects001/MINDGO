const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const frontend = path.join(root, "frontend");
const output = path.join(root, "dist");
const configuredOrigin = process.env.MINDGO_API_ORIGIN;

if (!configuredOrigin) {
  throw new Error("Set MINDGO_API_ORIGIN to the Render API origin before building for Vercel.");
}

let apiOrigin;
try {
  const parsedOrigin = new URL(configuredOrigin);
  const isLocal = ["localhost", "127.0.0.1"].includes(parsedOrigin.hostname);
  if (!["https:", ...(isLocal ? ["http:"] : [])].includes(parsedOrigin.protocol)) {
    throw new Error("The deployed API origin must use HTTPS.");
  }
  if (parsedOrigin.pathname !== "/" || parsedOrigin.search || parsedOrigin.hash) {
    throw new Error("MINDGO_API_ORIGIN must be an origin only, without a path or query.");
  }
  apiOrigin = parsedOrigin.origin;
} catch (error) {
  throw new Error(`Invalid MINDGO_API_ORIGIN: ${error.message}`);
}

fs.rmSync(output, {recursive: true, force: true});
fs.cpSync(frontend, output, {recursive: true});
fs.writeFileSync(
  path.join(output, "runtime-config.js"),
  `window.MINDGO_API_BASE = ${JSON.stringify(`${apiOrigin}/api`)};\n`,
  "utf8",
);

console.log(`Built Vercel frontend for ${apiOrigin}`);
