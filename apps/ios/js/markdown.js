import { artyFilePath } from "./links.js";

const TOKEN_MARK = "\u0000";
const TOKEN_PATTERN = /\u0000(\d+)\u0000/g;
const FENCE = /^\s*```/;
const HEADING = /^(#{1,6})\s+(.*)$/;
const QUOTE = /^\s*&gt;\s?(.*)$/;
const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const TABLE_RULE = /^:?-+:?$/;
const TRAILING_PUNCTUATION = new Set(".,;:!?)");
const MARKED = /[`*_[]|https?:/i;
const LINE_END = /\r\n|[\n\r\u2028\u2029]/;
const PICTURE = /!\[([^[\]]*)\]\(((?:(?!\]\()[^)\s]){1,2000})\)/g;
const NAMED_LINK = /\[([^[\]]+)\]\(((?:(?!\]\()[^)\s]){1,2000})\)/g;
const TABLE_BEGIN = '<div class="table-frame" tabindex="0" role="group" aria-label="Table">';
const MAX_TABLE_COLUMNS = 40;
const MAX_TABLE_ROWS = 500;
const MAX_TABLE_CELLS = 2500;
const MAX_ANSWER_PARTS = 4000;
const PLAIN_LINES = 200;
const PARTS_OF_A_FRAME = 20;
const PART = /<(?!\/)/g;
const WEB_LINK = /^https?:[/][/]/i;
const BARE_LINK = /https?:[/][/](?:(?!&quot;|&#39;|&lt;|&gt;)[^\s<>"])+/gi;

export function escapeHtml(text) {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function unescapeHtml(text) {
  return text.replace(/&#39;/g, "'").replace(/&quot;/g, "\"").replace(/&gt;/g, ">").replace(/&lt;/g, "<").replace(/&amp;/g, "&");
}

function linkHtml(label, escapedUrl) {
  const url = unescapeHtml(escapedUrl);
  const filePath = artyFilePath(url);
  if (filePath) return `<a href="#" class="arty-file" data-path="${escapeHtml(filePath)}">${label}</a>`;
  if (WEB_LINK.test(url)) return `<a href="${escapedUrl}" target="_blank" rel="noopener noreferrer">${label}</a>`;
  return null;
}

function imageHtml(alt, escapedUrl) {
  const filePath = artyFilePath(unescapeHtml(escapedUrl));
  if (filePath) return `<img class="arty-file-image" data-path="${escapeHtml(filePath)}" alt="${alt}">`;
  return linkHtml(alt || escapedUrl, escapedUrl);
}

function withoutTrailingPunctuation(url) {
  let end = url.length;
  while (TRAILING_PUNCTUATION.has(url[end - 1])) end -= 1;
  return url.slice(0, end);
}

export function renderInline(escaped) {
  if (!MARKED.test(escaped)) return escaped;
  const tokens = [];
  const keep = (html) => `${TOKEN_MARK}${tokens.push(html) - 1}${TOKEN_MARK}`;
  let text = escaped.replace(/`([^`]+)`/g, (_, code) => keep(`<code>${code}</code>`));
  text = text.replace(PICTURE, (whole, alt, url) => {
    const html = imageHtml(alt, url);
    return html ? keep(html) : whole;
  });
  text = text.replace(NAMED_LINK, (whole, label, url) => {
    const html = linkHtml(label, url);
    return html ? keep(html) : whole;
  });
  text = text.replace(BARE_LINK, (url) => {
    const bare = withoutTrailingPunctuation(url);
    return keep(linkHtml(bare, bare)) + url.slice(bare.length);
  });
  text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/__([^_]+)__/g, "<strong>$1</strong>");
  text = text.replace(/(^|[^\w*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>").replace(/(^|[^\w_])_([^_\s][^_]*)_(?!\w)/g, "$1<em>$2</em>");
  return text.replace(TOKEN_PATTERN, (_, index) => tokens[Number(index)]);
}

function listHtml(tag, items) {
  return `<${tag}>${items.map((item) => `<li>${renderInline(item)}</li>`).join("")}</${tag}>`;
}

function tableCells(line) {
  const row = line.trim().replace(/^\|/, "");
  const cells = [""];
  let isInCode = false;
  for (let index = 0; index < row.length; index += 1) {
    const isEscapedBar = row[index] === "\\" && row[index + 1] === "|";
    if (isEscapedBar) index += 1;
    if (row[index] === "`") isInCode = !isInCode;
    if (row[index] === "|" && !isEscapedBar && !isInCode) cells.push("");
    else cells[cells.length - 1] += row[index];
  }
  const written = cells.map((cell) => cell.trim());
  return written.at(-1) ? written : written.slice(0, -1);
}

function columnSide(rule) {
  if (!rule.endsWith(":")) return "";
  return rule.startsWith(":") ? "center" : "right";
}

function startsTable(lines, index) {
  if (!lines[index].includes("|") || !lines[index + 1]?.includes("-")) return false;
  const tableRules = tableCells(lines[index + 1]);
  return tableRules.length > 0 && tableRules.every((rule) => TABLE_RULE.test(rule)) && tableCells(lines[index]).length === tableRules.length;
}

function readTable(lines, start) {
  let next = start + 2;
  while (next < lines.length && lines[next].includes("|")) next += 1;
  if (next - start - 1 > MAX_TABLE_ROWS) return { html: textHtml(lines.slice(start, next)), next };
  const rows = [lines[start], ...lines.slice(start + 2, next)].map(tableCells);
  const cells = rows.reduce((count, row) => count + row.length, 0);
  const sides = tableCells(lines[start + 1]).map(columnSide);
  const isClean = sides.length <= MAX_TABLE_COLUMNS && cells <= MAX_TABLE_CELLS && rows.every((row) => row.length <= sides.length);
  return { html: isClean ? tableHtml(sides, rows) : textHtml(lines.slice(start, next)), next };
}

function tableHtml(sides, [head, ...rows]) {
  const rowHtml = (row, tag) => `<tr>${row.map((cell, column) => `<${tag}${sides[column] ? ` class="${sides[column]}"` : ""}>${renderInline(cell)}</${tag}>`).join("")}</tr>`;
  const table = `<table><thead>${rowHtml(head, "th")}</thead><tbody>${rows.map((row) => rowHtml(row, "td")).join("")}</tbody></table>`;
  return `${TABLE_BEGIN}${table}</div>`;
}

function textHtml(lines) {
  return `<p>${lines.map(renderInline).join("<br>")}</p>`;
}

function plainHtml(lines) {
  const pieces = [];
  for (let start = 0; start < lines.length; start += PLAIN_LINES) pieces.push(`<p class="plain">${lines.slice(start, start + PLAIN_LINES).join("\n")}</p>`);
  return pieces.join("");
}

function partsOf(html) {
  return html.match(PART).length + (html.startsWith(TABLE_BEGIN) ? PARTS_OF_A_FRAME : 0);
}

function withoutHalfATable(paragraph) {
  const firstBar = paragraph.findIndex((line) => line.trimStart().startsWith("|"));
  return firstBar < 0 ? paragraph : paragraph.slice(0, firstBar);
}

export function renderMarkdown(markdown, { isGrowing = false } = {}) {
  const lines = escapeHtml(String(markdown ?? "").replace(/\u0000/g, "")).split(LINE_END);
  const blocks = [];
  let partsLeft = MAX_ANSWER_PARTS;
  let index = 0;
  while (index < lines.length) {
    if (!lines[index].trim()) {
      index += 1;
      continue;
    }
    const { html, next } = readBlock(lines, index, isGrowing);
    partsLeft -= html ? partsOf(html) : 0;
    if (partsLeft < 0) return blocks.join("") + plainHtml(lines.slice(index));
    blocks.push(html);
    index = next;
  }
  return blocks.join("");
}

function readBlock(lines, start, isGrowing) {
  if (FENCE.test(lines[start])) return readCode(lines, start);
  const heading = lines[start].match(HEADING);
  if (heading) {
    const level = Math.min(heading[1].length + 2, 6);
    return { html: `<h${level}>${renderInline(heading[2])}</h${level}>`, next: start + 1 };
  }
  if (startsTable(lines, start)) return readTable(lines, start);
  return collectGroup(lines, start) ?? readParagraph(lines, start, isGrowing);
}

function readCode(lines, start) {
  let end = start + 1;
  while (end < lines.length && !FENCE.test(lines[end])) end += 1;
  return { html: `<pre><code>${lines.slice(start + 1, end).join("\n")}</code></pre>`, next: end + 1 };
}

function readParagraph(lines, start, isGrowing) {
  let next = start;
  while (next < lines.length && lines[next].trim() && !startsBlock(lines[next]) && !startsTable(lines, next)) next += 1;
  const paragraph = lines.slice(start, next);
  const shown = isGrowing && next === lines.length ? withoutHalfATable(paragraph) : paragraph;
  return { html: shown.length ? textHtml(shown) : "", next };
}

function startsBlock(line) {
  return FENCE.test(line) || HEADING.test(line) || QUOTE.test(line) || BULLET.test(line) || NUMBERED.test(line);
}

function collectGroup(lines, start) {
  for (const [pattern, wrap] of [
    [QUOTE, (items) => `<blockquote>${items.map(renderInline).join("<br>")}</blockquote>`],
    [BULLET, (items) => listHtml("ul", items)],
    [NUMBERED, (items) => listHtml("ol", items)],
  ]) {
    if (!pattern.test(lines[start])) continue;
    const items = [];
    let next = start;
    while (next < lines.length && pattern.test(lines[next])) items.push(lines[next++].match(pattern)[1]);
    return { html: wrap(items), next };
  }
  return null;
}

export function speakableText(markdown) {
  return String(markdown ?? "")
    .replace(/^[^\S\n]*>.*$\n?/gm, "")
    .replace(/```[\s\S]*?```/g, " (code) ")
    .replace(/!\[[^[\]]*]\((?:(?!]\()[^)]){1,2000}\)/g, "")
    .replace(/\[([^[\]]+)]\((?:(?!]\()[^)]){1,2000}\)/g, "$1")
    .replace(/[*`#_>]/g, "")
    .replace(/^[^\S\n]*[-•]\s+/gm, "")
    .trim();
}
