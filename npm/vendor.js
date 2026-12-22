// Runs before "npm pack" and "npm publish": puts a copy of PyYAML in npm/vendor,
// so people who install from npm never need pip.
"use strict";

const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { findPython } = require("./cli.js");

const PYYAML = "6.0.3";
const vendor = path.join(__dirname, "vendor");

const python = findPython();
if (!python) throw new Error("Python 3.10+ is needed to build the package.");
const [cmd, ...args] = python;

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "schematool-vendor-"));
execFileSync(cmd, [...args, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
  "--no-deps", "--no-compile", "--target", tmp, `PyYAML==${PYYAML}`], { stdio: ["ignore", 2, 2] });

// Start clean. Files go one by one because fs.rmSync can silently do nothing
// when the folder's path has non-English letters in it (seen on Windows, Node 24).
const out = path.join(vendor, "yaml");
fs.mkdirSync(out, { recursive: true });
for (const f of fs.readdirSync(out, { withFileTypes: true })) {
  if (f.isFile()) fs.unlinkSync(path.join(out, f.name)); // Python's __pycache__ can stay: it's never packed
}

// Copy only the Python files. The compiled speed-up fits just this computer,
// and PyYAML works without it.
for (const f of fs.readdirSync(path.join(tmp, "yaml"))) {
  if (f.endsWith(".py")) fs.copyFileSync(path.join(tmp, "yaml", f), path.join(out, f));
}
fs.copyFileSync(path.join(tmp, `pyyaml-${PYYAML}.dist-info`, "licenses", "LICENSE"), path.join(out, "LICENSE"));
fs.rmSync(tmp, { recursive: true, force: true });
console.error(`Bundled PyYAML ${PYYAML}.`);
