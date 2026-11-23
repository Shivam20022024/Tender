import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import test from "node:test";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const python = process.env.TENDERCRAWL_TEST_PYTHON;

test("real bridge reports missing executable and a fixture process exit without crashing", { skip: !python, timeout: 90000 }, async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "tendercrawl-job-test-"));
  fs.writeFileSync(path.join(root, "tender_scrapper.py"), 'print("ISOLATED TEST FIXTURE: expected failure", flush=True)\nraise SystemExit(7)\n');
  for (const [port, executable, missing] of [[8810, path.join(root, "missing-python.exe"), true], [8811, python!, false]] as const) {
    const child = spawn(process.execPath, [path.join(frontend, "node_modules/tsx/dist/cli.mjs"), "server/index.ts", "--static"], {
      cwd: frontend, env: { ...process.env, PORT: String(port), TENDERCRAWL_MODE: "live", TENDERCRAWL_ROOT: root, TENDERCRAWL_PYTHON: executable }, windowsHide: true, stdio: "ignore",
    });
    try {
      const url = `http://127.0.0.1:${port}`;
      let ready = false;
      for (let i = 0; i < 100; i++) {
        try { ready = (await fetch(url + "/api/status")).ok; } catch { /* Child is starting. */ }
        if (ready) break;
        await delay(200);
      }
      assert.ok(ready, "Test bridge failed to start");
      const response = await fetch(url + "/api/run/crawler", { method: "POST" });
      if (missing) {
        assert.equal(response.status, 503);
        assert.match((await response.json()).error, /Set TENDERCRAWL_PYTHON/);
      } else {
        assert.equal(response.status, 200);
        let state;
        for (let i = 0; i < 100; i++) {
          state = await (await fetch(url + "/api/status")).json();
          if (state.completed?.crawler) break;
          await delay(200);
        }
        assert.equal(state.completed.crawler.exitCode, 7);
        assert.deepEqual(state.running, {});
        const log = await (await fetch(url + "/api/logs/crawler")).json();
        assert.match(log.text, /ISOLATED TEST FIXTURE: expected failure/);
        assert.match(log.text, /finished: exit=7/);
      }
      assert.equal((await fetch(url + "/api/status")).status, 200, "Bridge must survive launch failures");
    } finally {
      if (child.pid && process.platform === "win32") {
        try { execFileSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" }); } catch { /* Already exited. */ }
      } else child.kill();
    }
  }
});
