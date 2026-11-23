/**
 * Python-compatible JSON for files that dashboard.py also writes.
 *
 * Python keeps the int/float distinction (20000000.0 stays a float) and
 * json.dumps(indent=2, ensure_ascii=False) prints floats with Python's repr.
 * JavaScript numbers lose that distinction, so floats read from disk are
 * wrapped in PyFloat and written back exactly as Python would write them.
 */

export class PyFloat {
  constructor(public readonly value: number) {}
  /** API responses (res.json) see a plain number. */
  toJSON(): number {
    return this.value;
  }
}

type ReviverContext = { source?: string };

/** JSON.parse that keeps floats (numbers written with "." or an exponent) as PyFloat. */
export function pyLoads(text: string): unknown {
  return JSON.parse(text, (_key: string, value: unknown, context?: ReviverContext) => {
    if (typeof value === "number" && context?.source && /[.eE]/.test(context.source)) {
      return new PyFloat(value);
    }
    return value;
  });
}

/** Python's repr() for a float, e.g. 20000000.0, 0.5, 1e-05, 1.5e+16. */
export function pyFloatRepr(x: number): string {
  if (Number.isNaN(x)) return "NaN";
  if (!Number.isFinite(x)) return x > 0 ? "Infinity" : "-Infinity";
  if (Object.is(x, -0)) return "-0.0";
  const [mantissa, expText] = x.toExponential().split("e");
  const exp = Number.parseInt(expText, 10);
  const negative = mantissa.startsWith("-");
  const digits = mantissa.replace("-", "").replace(".", "");
  const sign = negative ? "-" : "";
  if (exp < -4 || exp >= 16) {
    const m = digits.length > 1 ? `${digits[0]}.${digits.slice(1)}` : digits;
    return `${sign}${m}e${exp < 0 ? "-" : "+"}${String(Math.abs(exp)).padStart(2, "0")}`;
  }
  if (exp >= 0) {
    if (digits.length <= exp + 1) return `${sign}${digits}${"0".repeat(exp + 1 - digits.length)}.0`;
    return `${sign}${digits.slice(0, exp + 1)}.${digits.slice(exp + 1)}`;
  }
  return `${sign}0.${"0".repeat(-exp - 1)}${digits}`;
}

/** Equivalent of json.dumps(value, indent=2, ensure_ascii=False). */
export function pyDumps(value: unknown, level = 0): string {
  const pad = "  ";
  if (value === null || value === undefined) return "null";
  if (value instanceof PyFloat) return pyFloatRepr(value.value);
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : pyFloatRepr(value);
  if (typeof value === "boolean") return value ? "true" : "false";
  // JSON.stringify escapes the same characters as Python with ensure_ascii=False.
  if (typeof value === "string") return JSON.stringify(value);
  if (Array.isArray(value)) {
    if (value.length === 0) return "[]";
    const inner = value.map((item) => pad.repeat(level + 1) + pyDumps(item, level + 1));
    return `[\n${inner.join(",\n")}\n${pad.repeat(level)}]`;
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0) return "{}";
    const inner = entries.map(
      ([key, item]) => `${pad.repeat(level + 1)}${JSON.stringify(key)}: ${pyDumps(item, level + 1)}`,
    );
    return `{\n${inner.join(",\n")}\n${pad.repeat(level)}}`;
  }
  throw new TypeError(`Object of type ${typeof value} is not JSON serializable`);
}
