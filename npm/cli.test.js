"use strict";
const test = require("node:test");
const assert = require("node:assert");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const { candidates, findPython } = require("./cli.js");

const root = path.join(__dirname, "..");
const cli = (args, env = {}) =>
  spawnSync(process.execPath, [path.join(__dirname, "cli.js"), ...args],
    { encoding: "utf8", env: { ...process.env, ...env } });

test("versions match everywhere", () => {
  const { version } = require("../package.json");
  assert.match(fs.readFileSync(path.join(root, "pyproject.toml"), "utf8"), new RegExp(`^version = "${version}"$`, "m"));
  assert.match(fs.readFileSync(path.join(root, "src/schematool/__init__.py"), "utf8"), new RegExp(`__version__ = "${version}"`));
});

test("skips old Pythons and the Windows Store stub", () => {
  const run = (cmd) => ({
    stub: { status: 9009, stdout: "" }, old: { status: 0, stdout: "old\n" },
    good: { status: 0, stdout: "schematool-ok\r\n" },
  })[cmd] ?? { error: new Error("ENOENT") };
  assert.deepEqual(findPython([["gone"], ["stub"], ["old"], ["good", "-3"]], run), ["good", "-3"]);
  assert.equal(findPython([["gone"], ["old"]], run), null);
});

test("SCHEMATOOL_PYTHON wins", () => {
  assert.deepEqual(candidates({ SCHEMATOOL_PYTHON: "/x/python" }), [["/x/python"]]);
});

test("runs the real program and passes on exit codes", () => {
  const ok = cli(["parts"]);
  assert.equal(ok.status, 0, ok.stderr);
  assert.match(ok.stdout, /bme280/);
  assert.equal(cli(["show", "flux-capacitor"]).status, 2);
});

test("says so when there is no Python", () => {
  const r = cli(["parts"], { SCHEMATOOL_PYTHON: "no-such-python" });
  assert.equal(r.status, 127);
  assert.match(r.stderr, /needs Python 3\.10/);
});
