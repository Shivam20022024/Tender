import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { pythonProblem, resolvePython, runsScript } from "../server/runtime.ts";

test("Windows executable resolution and explicit override", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "tendercrawl-runtime-"));
  const win = path.join(root, ".venv", "Scripts", "python.exe");
  fs.mkdirSync(path.dirname(win), { recursive: true });
  fs.writeFileSync(win, "test marker");
  assert.equal(resolvePython(root, undefined, "win32"), win);
  assert.equal(resolvePython(root, "X:/explicit/missing.exe", "win32"), path.resolve("X:/explicit/missing.exe"));
  assert.match(pythonProblem(path.join(root, "missing.exe"), "TENDERCRAWL_PYTHON")!, /Set TENDERCRAWL_PYTHON/);
});

test("process identity tolerates quoted spaces but excludes other checkouts and prefix matches", () => {
  assert.equal(runsScript('python.exe -u "E:\\My Work\\tender_scrapper.py"', "E:/My Work/tender_scrapper.py"), true);
  assert.equal(runsScript('python.exe "E:\\Other\\tender_scrapper.py"', "E:/My Work/tender_scrapper.py"), false);
  assert.equal(runsScript('python /work/tender_scrapper.py.backup', "/work/tender_scrapper.py"), false);
});
