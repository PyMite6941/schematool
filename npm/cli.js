#!/usr/bin/env node
// Starts the Python program that ships inside this package.
"use strict";

const { spawnSync } = require("node:child_process");
const path = require("node:path");

const PROBE = "import sys; print('schematool-ok' if sys.version_info >= (3, 10) else 'old')";

function candidates(env = process.env, platform = process.platform) {
  if (env.SCHEMATOOL_PYTHON) return [[env.SCHEMATOOL_PYTHON]];
  return platform === "win32"
    ? [["py", "-3"], ["python"], ["python3"]]
    : [["python3"], ["python"]];
}

// The check has to run Python: on Windows "python" can be a stub that only opens the Store.
function findPython(list = candidates(), run = spawnSync) {
  for (const [cmd, ...args] of list) {
    const r = run(cmd, [...args, "-c", PROBE], { encoding: "utf8", windowsHide: true, timeout: 15000 });
    if (!r.error && r.status === 0 && r.stdout.trim() === "schematool-ok") return [cmd, ...args];
  }
  return null;
}

function main(argv) {
  const python = findPython();
  if (!python) {
    console.error(
      "schematool needs Python 3.10 or newer, and I couldn't find it.\n" +
        "Install it from https://www.python.org/downloads/ or, if you have it somewhere\n" +
        "unusual, set SCHEMATOOL_PYTHON to its full path."
    );
    return 127;
  }
  const [cmd, ...args] = python;
  const r = spawnSync(cmd, [...args, path.join(__dirname, "run.py"), ...argv], { stdio: "inherit" });
  if (r.error) {
    console.error(`schematool: couldn't start Python: ${r.error.message}`);
    return 1;
  }
  return r.status ?? 1;
}

module.exports = { candidates, findPython, main };
if (require.main === module) process.exitCode = main(process.argv.slice(2));
