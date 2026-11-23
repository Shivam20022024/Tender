import fs from "node:fs";
import path from "node:path";
import { execFile, execFileSync } from "node:child_process";

/** Explicit overrides fail closed; a stale override must not silently pick another Python. */
export function resolvePython(root: string, override?: string, platform = process.platform): string {
  if (override) return path.resolve(override);
  const candidates = platform === "win32"
    ? [path.join(root, ".venv", "Scripts", "python.exe"), path.join(root, ".venv", "bin", "python")]
    : [path.join(root, ".venv", "bin", "python"), path.join(root, ".venv", "Scripts", "python.exe")];
  return candidates.find((candidate) => fs.existsSync(candidate)) ?? candidates[0];
}

export function pythonProblem(python: string, variable: string): string | null {
  if (!fs.existsSync(python) || !fs.statSync(python).isFile()) return `Python executable not found: ${python}. Set ${variable} to a compatible Python executable, or start with Start-Live.cmd.`;
  try {
    execFileSync(python, ["-B", "-c", "import sys; assert sys.version_info >= (3, 10)"], { timeout: 8000, windowsHide: true, stdio: "ignore" });
    return null;
  } catch {
    return `Python could not run on this machine: ${python}. A copied macOS environment cannot run on Windows. Set ${variable} to a compatible Windows Python 3.10+ executable.`;
  }
}

let cachedProcesses: { at: number; commands: { pid: number; command: string }[] } | undefined;
/** Exact absolute script paths distinguish this isolated instance from other local checkouts. */
export function pythonProcesses(): { pid: number; command: string }[] {
  if (cachedProcesses && Date.now() - cachedProcesses.at < 15000) return cachedProcesses.commands;
  if (process.platform === "win32") {
    const previous = cachedProcesses?.commands ?? [];
    cachedProcesses = { at: Date.now(), commands: previous };
    // CIM can be slow on Windows. Never block status, logs or page loading on OS discovery.
    execFile("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", "Get-CimInstance Win32_Process -Filter \"Name = 'python.exe' OR Name = 'pythonw.exe'\" | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"], { encoding: "utf8", timeout: 6000, windowsHide: true }, (error, text) => {
      if (error) return;
      try {
        const parsed = text.trim() ? JSON.parse(text) : [];
        cachedProcesses = { at: Date.now(), commands: (Array.isArray(parsed) ? parsed : [parsed]).filter((row) => row.CommandLine).map((row) => ({ pid: Number(row.ProcessId), command: String(row.CommandLine) })) };
      } catch { /* Own child tracking remains available. */ }
    });
    return previous;
  }
  let commands: { pid: number; command: string }[] = [];
  try {
      const text = execFileSync("ps", ["-axo", "pid=,command="], { encoding: "utf8", timeout: 3000 });
      commands = text.split("\n").flatMap((line) => {
        const match = line.trim().match(/^(\d+)\s+(.*)$/);
        return match && /(?:^|\/)python[\w.]*\s/.test(match[2]) ? [{ pid: Number(match[1]), command: match[2] }] : [];
      });
  } catch { /* The bridge still tracks its own children if OS process discovery is unavailable. */ }
  cachedProcesses = { at: Date.now(), commands };
  return commands;
}

export function runsScript(command: string, script: string): boolean {
  const normalized = command.replace(/\\/g, "/").toLowerCase();
  const target = script.replace(/\\/g, "/").toLowerCase();
  return normalized.includes(`"${target}"`) || normalized.split(/\s+/).includes(target);
}

export interface JobExit { exitCode: number | null; signal: string | null; finishedAt: string; error?: string }
