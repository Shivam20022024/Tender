import type { Content, ContentTable, ContentText, CustomTableLayout, Style, TableCell, TDocumentDefinitions } from "pdfmake/interfaces";
import { loadReportFonts, reportTextRuns, type ReportFonts } from "./fonts";
import { fieldLabel, type ReportField, type ReportSection, type TenderReportModel } from "./tenderReportModel";

const INK = "#24313D", BLUE = "#36556F", MUTED = "#5B6770", RULE = "#D9E0E5", PALE = "#F1F4F6";
const LIMITATION = "Screening assessment only. Verify requirements against official tender documents.";
const SNAPSHOT = "Company-profile version was not recorded. Correspondence to the current company profile cannot be verified. This PDF reproduces the stored assessment without reassessment.";
type TextOptions = Style & { headlineLevel?: number; link?: string; width?: number; id?: string };
const short = (text: string, limit: number) => Array.from(text).length > limit ? Array.from(text).slice(0, limit - 1).join("") + "…" : text;

/** Optional line-break hints for pathological unbroken source tokens. The model is unchanged. */
export function wrapLongTokens(text: string, limit = 30): string {
  return text.replace(/\S+/gu, (token) => {
    if (Array.from(token).length <= limit) return token;
    const graphemes: string[] = [];
    const Segmenter = (Intl as unknown as { Segmenter: new (locale: string, options: { granularity: string }) => { segment(text: string): Iterable<{ segment: string }> } }).Segmenter;
    for (const piece of new Segmenter("en", { granularity: "grapheme" }).segment(token)) graphemes.push(piece.segment);
    const chunks: string[] = [];
    for (let index = 0; index < graphemes.length; index += limit) chunks.push(graphemes.slice(index, index + limit).join(""));
    return chunks.join("\u200b");
  });
}

export function buildDocumentDefinition(model: TenderReportModel): TDocumentDefinitions {
  const unsupported = new Set<string>();
  const text = (value: string, style: TextOptions = {}, wrapAt = 30): ContentText => ({ text: reportTextRuns(wrapLongTokens(value, wrapAt), unsupported), ...style });
  const paragraph = (value: string, style: TextOptions = {}): ContentText => text(value, { margin: [0, 0, 0, 5], ...style });
  const tableLayout: CustomTableLayout = {
    hLineWidth: (index) => index === 0 ? 0 : 0.45,
    vLineWidth: () => 0,
    hLineColor: () => RULE,
    paddingLeft: () => 6, paddingRight: () => 6,
    paddingTop: () => 7, paddingBottom: () => 7,
    fillColor: (row) => row === 0 ? PALE : null,
  };
  const fields = (values: ReportField[], labelWidth = 135): Content => ({
    table: { widths: [labelWidth, "*"], body: values.map((item) => [
      text(item.label, { color: MUTED, fontSize: 8.6 }),
      { stack: [text(item.value), ...(item.source ? [text(`Source: ${item.source}`, { color: MUTED, fontSize: 8, margin: [0, 3, 0, 0] })] : [])] },
    ]) },
    layout: { hLineWidth: () => 0.35, vLineWidth: () => 0, hLineColor: () => RULE, paddingLeft: () => 0, paddingRight: () => 10, paddingTop: () => 4, paddingBottom: () => 5 },
    margin: [0, 0, 0, 8],
  });
  const informationGrid = (values: ReportField[]): Content => {
    const cells = values.map((item): TableCell => ({ stack: [text(item.label, { color: MUTED, fontSize: 8, margin: [0, 0, 0, 2] }), text(item.value)] }));
    const body: TableCell[][] = [];
    for (let index = 0; index < cells.length; index += 2) body.push([cells[index], cells[index + 1] ?? text("")]);
    return { table: { widths: ["*", "*"], body }, layout: { hLineWidth: () => 0.35, vLineWidth: () => 0, hLineColor: () => RULE, paddingLeft: () => 0, paddingRight: () => 13, paddingTop: () => 4, paddingBottom: () => 5 }, margin: [0, 0, 0, 8] };
  };
  let sectionNumber = 0;
  const heading = (title: string): ContentText => text(`${String(++sectionNumber).padStart(2, "0")}  ${title}`, { fontSize: 11.5, bold: true, color: BLUE, margin: [0, 16, 0, 8], headlineLevel: 1, ...(title === "Detailed requirement assessment" ? { id: "requirements-heading" } : {}) });
  const subsection = (title: string): ContentText => text(title, { bold: true, color: INK, fontSize: 10, margin: [0, 9, 0, 5], headlineLevel: 2 });
  const sections = (items: ReportSection[], lead?: Content): Content[] => items.flatMap((section, index): Content[] => {
    const titles = [...(index === 0 && lead ? [lead] : []), subsection(section.title)];
    const list = section.items ?? [];
    if (section.fields?.length && section.fields[0].value.length < 1400 && section.fields[0].value.split("\n").length < 20) {
      return [{ stack: [...titles, fields([section.fields[0]])], unbreakable: true }, ...(section.fields.length > 1 ? [fields(section.fields.slice(1))] : []), ...list.map((item) => paragraph(item))];
    }
    if (!section.fields?.length && list[0] && list[0].length < 1800 && list[0].split("\n").length < 25) {
      return [{ stack: [...titles, paragraph(list[0])], unbreakable: true }, ...list.slice(1).map((item) => paragraph(item))];
    }
    return [...titles, ...(section.fields?.length ? [fields(section.fields)] : []), ...list.map((item) => paragraph(item))];
  });
  const content: Content[] = [
    text("TENDER ELIGIBILITY ASSESSMENT", { fontSize: 17, bold: true, color: INK, margin: [0, 0, 0, 5] }),
    text(model.title, { fontSize: 12.5, color: INK, margin: [0, 0, 0, 10] }),
    informationGrid([
      { label: "Tender reference", value: model.identity },
      { label: "Portal / assessment identity", value: `${model.portal} · ${model.stableKey}` },
      ...(model.internalId ? [{ label: "Internal GAIL tender ID", value: model.internalId }] : []),
      { label: "Company", value: model.company },
      { label: "Assessment generated", value: model.assessmentTime },
      { label: "PDF exported", value: model.exportTime },
      ...model.metadata,
    ]),
    text(`Company classification: ${model.classification.summary}`, { bold: true, color: BLUE, margin: [0, 3, 0, 4] }),
    ...model.classification.details.map((line) => paragraph(line, { fontSize: 8.4, color: MUTED, margin: [0, 0, 0, 2] })),
    paragraph(SNAPSHOT, { fontSize: 8.2, color: MUTED, margin: [0, 7, 0, 0] }),
    { stack: [heading("Assessment summary"), informationGrid([
      { label: "Screening decision", value: model.decision },
      ...(model.storedStatus ? [{ label: "Stored status", value: model.storedStatus }] : []),
      { label: "Prequalification stage", value: model.stage },
      { label: model.score.label, value: model.score.value === null ? model.score.execution.startsWith("Not evaluated") ? "Not evaluated" : "Not recorded" : `${model.score.value.toFixed(1)} / 100` },
      { label: "Score execution", value: model.score.execution },
      ...(model.criteriaMatched !== null ? [{ label: "Stage-1 criteria matched", value: `${model.criteriaMatched}% (distinct criteria; separate from suitability)` }] : []),
      { label: "Stored requirement findings", value: `${model.findings.length} total · ${model.passedCount} potentially met · ${model.failedCount} potentially not met · ${model.verificationCount} unresolved` },
    ])], unbreakable: true },
    ...(model.stageReason ? [paragraph(model.stageReason)] : []),
    ...(model.negativeReasons.length ? [paragraph(`Recorded reasons against: ${model.negativeReasons.join("; ")}`, { color: "#8A3838" })] : []),
    ...(model.positiveReasons.length ? [paragraph(`Recorded supporting reasons: ${model.positiveReasons.join("; ")}`)] : []),
    paragraph(model.verificationCount ? `${model.verificationCount} finding(s) remain unresolved. Selected / Potential does not establish legal eligibility.` : "The decision reflects the stored screening findings, not official eligibility approval.", { fontSize: 9, color: "#76511E", margin: [0, 3, 0, 2] }),
    heading("Detailed requirement assessment"),
  ];

  if (!model.findings.length) content.push(paragraph("No requirement findings were recorded. This does not establish that the tender has no mandatory conditions."));
  else {
    const groups: { breakable: boolean; rows: TableCell[][] }[] = [];
    const estimatedLines = (value: string, width: number) => value.split("\n").reduce((sum, line) => sum + Math.max(1, Math.ceil(Array.from(line).length / width)), 0);
    for (const finding of model.findings) {
      // Keep ordinary findings intact, while permitting genuinely oversized findings to span pages.
      // Separate runs use the same repeated column header and preserve the original finding order.
      const breakable = Math.max(estimatedLines(finding.category, 10), estimatedLines(finding.status, 15) + estimatedLines(finding.originalStatus ?? "", 15), estimatedLines(finding.clause, 36) + estimatedLines(finding.reason, 36) + 6) > 34;
      let group = groups[groups.length - 1];
      if (!group || group.breakable !== breakable) { group = { breakable, rows: [] }; groups.push(group); }
      const tone = finding.status.toLowerCase() === "potentially does not meet" ? "#8A3838" : finding.status.toLowerCase() === "potentially meets" ? "#335A46" : "#76511E";
      group.rows.push([
        { stack: [text(`R${String(finding.number).padStart(3, "0")}`, { color: MUTED, fontSize: 8, margin: [0, 0, 0, 3] }), text(fieldLabel(finding.category), { fontSize: 9 }, 10)] },
        { stack: [text(finding.status, { color: tone, fontSize: 9, bold: true }, 13), ...(finding.originalStatus ? [text(`Originally: ${finding.originalStatus}`, { color: MUTED, fontSize: 8, margin: [0, 5, 0, 0] }, 13)] : [])] },
        { stack: [
          text("TENDER CONDITION", { color: MUTED, bold: true, fontSize: 7.5, margin: [0, 0, 0, 2] }),
          text(finding.clause || "Not recorded", { margin: [0, 0, 0, 6] }),
          text("RECORDED EXPLANATION", { color: MUTED, bold: true, fontSize: 7.5, margin: [0, 0, 0, 2] }),
          text(finding.reason || "No explanation recorded"),
        ] },
      ]);
    }
    for (const [index, group] of groups.entries()) {
      const header: TableCell[] = [text("Requirement", { bold: true, color: BLUE }), text("Recorded status", { bold: true, color: BLUE }), text("Tender condition and assessment explanation", { bold: true, color: BLUE })];
      const findingTable: ContentTable & { id?: string } = { id: group.breakable ? `oversized-finding-table-${index}` : undefined, table: { headerRows: 1, widths: [78, 93, "*"], dontBreakRows: !group.breakable, ...(group.breakable ? {} : { keepWithHeaderRows: 1 }), body: [header, ...group.rows] }, layout: tableLayout, fontSize: 9.5, margin: [0, 0, 0, 3] };
      content.push(findingTable);
    }
  }

  if (model.scoring.length || model.matching.length || model.score.execution.startsWith("Not evaluated")) {
    let lead: Content | undefined = heading("Scoring and matching detail");
    if (model.score.execution.startsWith("Not evaluated")) { content.push({ stack: [lead, paragraph("Suitability score: Not evaluated. The stored zero is a skipped-stage placeholder, not a calculated relevance score.")], unbreakable: true }); lead = undefined; }
    if (model.scoring.length) { content.push({ stack: [...(lead ? [lead] : []), informationGrid(model.scoring)], unbreakable: true }, paragraph("Component values and weights are reproduced as stored; they have not been recomputed or renormalized.", { fontSize: 8.2, color: MUTED })); lead = undefined; }
    content.push(...sections(model.matching, lead));
  }
  if (model.qualifications.length) content.push(...sections(model.qualifications, heading("Recorded relaxations and qualification conditions")));
  if (model.evidence.length || model.references.length || model.review.length || model.method) {
    let lead: Content | undefined = heading("Supporting evidence and review issues");
    for (const item of model.evidence) {
      content.push(...sections([{ title: item.title, items: [item.text, ...(item.reference ? [`Reference: ${item.reference}`] : [])] }], lead)); lead = undefined;
    }
    if (model.references.length) {
      for (const [index, reference] of model.references.entries()) {
        const detail = `${reference.label}${reference.detail ? `: ${reference.detail}` : ""}`;
        if (index === 0) { content.push(...sections([{ title: "Document and portal references", items: [detail] }], lead)); lead = undefined; }
        else content.push(paragraph(detail));
        if (reference.url) content.push(text(reference.url, { link: reference.url, color: BLUE, fontSize: 8.5, margin: [0, 0, 0, 7] }));
      }
      content.push(paragraph("Document availability is reproduced from the assessment; no source documents were fetched for this export.", { color: MUTED, fontSize: 8.2 }));
    }
    if (model.review.length) { content.push(...sections([{ title: "Recorded review flags and missing information", items: model.review }], lead)); lead = undefined; }
    if (model.method) content.push(...sections([{ title: "Recorded assessment method", items: [model.method] }], lead));
  }
  if (model.recommendation.length) content.push(...sections(model.recommendation, heading("Recorded recommendations")));
  if (unsupported.size) content.push(...sections([{ title: "Source-character notation", items: [`The source contains glyphs without a supported meaning or font mapping: ${[...unsupported].join(", ")}. Their positions are explicitly marked [source U+XXXX]; no replacement meaning has been inferred.`] }]));

  return {
    pageSize: "A4", pageOrientation: "portrait", pageMargins: [51, 56, 51, 65],
    info: { title: `Tender Eligibility Assessment — ${model.identity}`, author: "TenderCrawl", subject: `${model.portal} ${model.stableKey}`, creator: "TenderCrawl individual assessment export" },
    defaultStyle: { font: "ReportSans", fontSize: 9.5, color: INK, lineHeight: 1.15 },
    content,
    header: (page) => ({ margin: [51, 25, 51, 0], columns: [text("TENDERCRAWL  /  ASSESSMENT", { fontSize: 7.5, color: MUTED }), text(page === 1 ? model.portal : `${model.portal} · ${short(model.identity, 56)}`, { fontSize: 7.5, alignment: "right", color: MUTED })] }),
    footer: (page, total) => ({ margin: [51, 12, 51, 0], stack: [
      { columns: [text(`${model.portal} · ${short(model.identity, 66)}`, { fontSize: 7.2, color: MUTED }), text(`Page ${page} of ${total}`, { alignment: "right", width: 75, fontSize: 7.2, color: MUTED })] },
      text(`PDF exported: ${model.exportTime}`, { fontSize: 7, color: MUTED, margin: [0, 3, 0, 0] }),
      text(LIMITATION, { fontSize: 7, color: MUTED, margin: [0, 3, 0, 0] }),
    ] }),
    // Heading/introduction pairs above are structural keep-together blocks. Do not
    // force breaks inside those blocks: that creates blank pages in pdfmake.
    pageBreakBefore: (current) => Boolean((current.id === "requirements-heading" || current.id?.startsWith("oversized-finding-table-")) && current.startPosition.top > 620),
  };
}

type PdfRuntime = typeof import("pdfmake/build/pdfmake");
let runtimePromise: Promise<PdfRuntime> | undefined;
function runtime(): Promise<PdfRuntime> {
  if (!runtimePromise) runtimePromise = import("pdfmake/build/pdfmake").then((module) => ((module as unknown as { default?: PdfRuntime }).default ?? module)).catch((error) => { runtimePromise = undefined; throw error; });
  return runtimePromise;
}

/** pdfmake 0.3.7 uses explicit font/VFS registration and a Promise-based Blob API. */
export async function createTenderReportBlob(model: TenderReportModel, suppliedFonts?: ReportFonts): Promise<Blob> {
  const [pdf, fonts] = await Promise.all([runtime(), suppliedFonts ? Promise.resolve(suppliedFonts) : loadReportFonts()]);
  const definition = buildDocumentDefinition(model);
  pdf.setFonts(fonts.fonts);
  pdf.addVirtualFileSystem(fonts.vfs);
  pdf.setUrlAccessPolicy(() => false);
  const blob = await pdf.createPdf(definition).getBlob();
  if (!blob.size) throw new Error("The PDF renderer returned an empty document.");
  return blob;
}
