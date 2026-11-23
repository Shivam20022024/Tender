import type { TFontDictionary } from "pdfmake/interfaces";
import coverage from "./assets/glyphCoverage.json";

export type ReportFont = "ReportSans" | "ReportDevanagari" | "ReportSymbols" | "ReportMath";
export interface ReportTextRun { text: string; font: ReportFont }
export interface ReportFonts { vfs: Record<string, string>; fonts: TFontDictionary }

const FILES = {
  "NotoSans-Regular.ttf": new URL("./assets/NotoSans-Regular.ttf", import.meta.url).href,
  "NotoSans-Bold.ttf": new URL("./assets/NotoSans-Bold.ttf", import.meta.url).href,
  "Mukta-Regular.ttf": new URL("./assets/Mukta-Regular.ttf", import.meta.url).href,
  "NotoSansSymbols2-Regular.ttf": new URL("./assets/NotoSansSymbols2-Regular.ttf", import.meta.url).href,
  "NotoSansMath-Regular.ttf": new URL("./assets/NotoSansMath-Regular.ttf", import.meta.url).href,
};
export const REPORT_FONT_DICTIONARY: TFontDictionary = {
  ReportSans: { normal: "NotoSans-Regular.ttf", bold: "NotoSans-Bold.ttf", italics: "NotoSans-Regular.ttf", bolditalics: "NotoSans-Bold.ttf" },
  ReportDevanagari: { normal: "Mukta-Regular.ttf", bold: "Mukta-Regular.ttf", italics: "Mukta-Regular.ttf", bolditalics: "Mukta-Regular.ttf" },
  ReportSymbols: { normal: "NotoSansSymbols2-Regular.ttf", bold: "NotoSansSymbols2-Regular.ttf", italics: "NotoSansSymbols2-Regular.ttf", bolditalics: "NotoSansSymbols2-Regular.ttf" },
  ReportMath: { normal: "NotoSansMath-Regular.ttf", bold: "NotoSansMath-Regular.ttf", italics: "NotoSansMath-Regular.ttf", bolditalics: "NotoSansMath-Regular.ttf" },
};
const has = (file: keyof typeof coverage, code: number) => coverage[file].some(([start, end]) => code >= start && code <= end);

/** Keep consecutive Devanagari characters in one shaping run, including joiners. */
export function reportTextRuns(value: string, unsupported?: Set<string>): ReportTextRun[] {
  const output: ReportTextRun[] = [];
  for (const character of value.replace(/\r\n?/g, "\n")) {
    const code = character.codePointAt(0)!;
    let text = character, font: ReportFont = "ReportSans";
    const previous = output[output.length - 1];
    if (character === "\t") text = "    ";
    else if (code === 0x200c || code === 0x200d) font = previous?.font ?? "ReportDevanagari";
    else if (/\p{Script_Extensions=Devanagari}/u.test(character) && has("Mukta-Regular.ttf", code)) font = "ReportDevanagari";
    else if (character === "\n" || has("NotoSans-Regular.ttf", code)) font = "ReportSans";
    else if (has("NotoSansSymbols2-Regular.ttf", code)) font = "ReportSymbols";
    else if (has("NotoSansMath-Regular.ttf", code)) font = "ReportMath";
    else {
      const point = `U+${code.toString(16).toUpperCase().padStart(4, "0")}`;
      if (/\p{Script_Extensions=Devanagari}/u.test(character)) throw new Error(`A required Devanagari character (${point}) is missing from the report font.`);
      unsupported?.add(point);
      text = `[source ${point}]`;
    }
    // Split long unbroken strings at layout time without changing their selectable text.
    if (previous?.font === font) previous.text += text;
    else output.push({ text, font });
  }
  return output.length ? output : [{ text: "", font: "ReportSans" }];
}

let fontPromise: Promise<ReportFonts> | undefined;
export function loadReportFonts(): Promise<ReportFonts> {
  if (!fontPromise) fontPromise = Promise.all(Object.entries(FILES).map(async ([name, url]) => {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`The local PDF font could not be loaded (${name}). Reload the application and retry.`);
    const bytes = new Uint8Array(await response.arrayBuffer());
    let binary = "";
    for (let start = 0; start < bytes.length; start += 0x8000) binary += String.fromCharCode(...bytes.subarray(start, start + 0x8000));
    return [name, btoa(binary)] as const;
  })).then((entries) => ({ vfs: Object.fromEntries(entries), fonts: REPORT_FONT_DICTIONARY })).catch((error) => { fontPromise = undefined; throw error; });
  return fontPromise;
}
