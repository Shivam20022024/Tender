import sectorFields from "../config/sectorFields.json";

/** One exact, integer-INR parser shared by the form and publication boundary. */
export function parseMaxEmd(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  if (typeof value === "number") {
    if (Number.isSafeInteger(value) && value >= 0) return value;
    throw new Error("Maximum Acceptable EMD must be a nonnegative, safe whole INR amount.");
  }
  if (typeof value !== "string") throw new Error("Enter an INR amount or leave EMD blank.");
  const text = value.trim().replace(/^(?:₹|INR\s*)\s*/i, "");
  if (!text && !value.trim()) return null;
  const match = /^(\d[\d,]*)(?:\.(\d+))?\s*(lakh[s]?|lac[s]?|crore[s]?)?$/i.exec(text);
  if (!match) throw new Error("Enter an INR amount, e.g. 500000 or 5 lakh; negative or unknown units are invalid.");
  const [, integer, fraction = "", unit = ""] = match;
  if (integer.includes(",") && !/^(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})$/.test(integer))
    throw new Error("Check the EMD amount's comma grouping.");
  if (integer.length + fraction.length > 40) throw new Error("EMD amount is outside the supported range.");
  const factor = unit.toLowerCase().startsWith("cr") ? 10000000n : unit ? 100000n : 1n;
  const numerator = BigInt(integer.replace(/,/g, "") + fraction) * factor;
  const denominator = 10n ** BigInt(fraction.length);
  if (numerator % denominator || numerator / denominator > BigInt(Number.MAX_SAFE_INTEGER))
    throw new Error("EMD must resolve to a safe whole INR amount without rounding.");
  return Number(numerator / denominator);
}

export const formatInr = (value: number) => new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", maximumFractionDigits: 0,
}).format(value);

export function acceptedSectors(values: unknown): string[] {
  return Array.isArray(values) ? [...new Set(values.filter((s): s is string => typeof s === "string" && Object.prototype.hasOwnProperty.call(sectorFields, s)))] : [];
}

/** Suggestions use already-grounded activities, never tender search or another inference pass. */
export function sectorSuggestions(profile: Record<string, any>): string[] {
  const paths = ["business.description", "business.products_services", "business.capabilities"];
  const text = paths.flatMap(path => {
    const proof = profile?.provenance?.[path];
    if (proof?.basis !== "document_supported") return [];
    const value = path.split(".").reduce((v, k) => v?.[k], profile);
    // Qualified sources are not affirmative sector evidence.
    const quotes = (proof.evidence || []).map((e: any) => e.quote).join(" ");
    if (/\b(?:not|no|assumed|fictional|simulated|unverified|requires?|purchases?|seeking)\b/i.test(quotes)) return [];
    return Array.isArray(value) ? value : [value || ""];
  }).join("; ").toLowerCase();
  const phrases: Record<string, string[]> = {
    "IT services": ["it services", "information technology services", "software development"],
    "Consultancy & professional services": ["consultancy and professional services", "consultancy & professional services"],
  };
  return Object.keys(sectorFields).filter(sector => sector !== "Other / custom sector" &&
    (phrases[sector] || [sector.toLowerCase()]).some(phrase => new RegExp(`\\b${phrase.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`, "i").test(text)));
}

/** Review decisions follow surviving rows when a user removes an array item. */
export function pathsAfterRemoval(paths: string[], group: string, removed: number): string[] {
  return paths.flatMap(path => {
    if (!path.startsWith(group + ".")) return [path];
    const tail = path.slice(group.length + 1), match = /^(\d+)(.*)$/.exec(tail);
    if (!match) return [path];
    const index = Number(match[1]);
    return index === removed ? [] : [`${group}.${index > removed ? index - 1 : index}${match[2]}`];
  });
}
