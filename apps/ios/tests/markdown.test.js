import assert from "node:assert/strict";
import { test } from "node:test";
import { renderMarkdown, speakableText } from "../js/markdown.js";
import { splitPhoneAction } from "../js/phone.js";
import { artyFilePath, fileNameFromPath, mediaKind } from "../js/links.js";

test("html in a reply is shown as text, never run", () => {
  const html = renderMarkdown("<script>alert(1)</script> <img src=x onerror=alert(1)>");
  assert.equal(html.includes("<script>"), false);
  assert.equal(html.includes("<img"), false);
  assert.match(html, /&lt;script&gt;/);
});

test("only web and Arty file links become links", () => {
  assert.equal(renderMarkdown("[click](javascript:alert(1))").includes("<a"), false);
  assert.equal(renderMarkdown("[x](data:text/html,hi)").includes("<a"), false);
  const quoted = renderMarkdown("[x](https://a.example/\"onmouseover=\"alert(1))");
  assert.equal(quoted.includes("\" onmouseover"), false);
  assert.match(renderMarkdown("[docs](https://example.com/a_b_c)"),
    /<a href="https:\/\/example.com\/a_b_c" target="_blank" rel="noopener noreferrer">docs<\/a>/);
});

test("Arty's files open through the app and pictures load through it", () => {
  assert.match(renderMarkdown("[report.pdf](http://192.0.2.13:8443/arty-files/ab/tok/report.pdf)"),
    /<a href="#" class="arty-file" data-path="\/arty-files\/ab\/tok\/report.pdf">report.pdf<\/a>/);
  assert.match(renderMarkdown("![chart](http://192.0.2.13:8443/arty-files/ab/tok/chart.png)"),
    /<img class="arty-file-image" data-path="\/arty-files\/ab\/tok\/chart.png" alt="chart">/);
  assert.equal(renderMarkdown("![x](https://tracker.example/pixel.png)").includes("<img"), false);
});

test("bare web addresses become links without the full stop after them", () => {
  assert.equal(renderMarkdown("See https://example.com/page."),
    "<p>See <a href=\"https://example.com/page\" target=\"_blank\" rel=\"noopener noreferrer\">https://example.com/page</a>.</p>");
});

test("common markdown renders", () => {
  assert.equal(renderMarkdown("## Plan\n- **one**\n- *two*\n\n1. a\n2. b"),
    "<h4>Plan</h4><ul><li><strong>one</strong></li><li><em>two</em></li></ul><ol><li>a</li><li>b</li></ol>");
  assert.equal(renderMarkdown("```\nif a < b:\n  print(1)\n```"), "<pre><code>if a &lt; b:\n  print(1)</code></pre>");
  assert.equal(renderMarkdown("use `rm -rf *` carefully"), "<p>use <code>rm -rf *</code> carefully</p>");
  assert.equal(renderMarkdown("> Bins tonight\n\nline one\nline two"), "<blockquote>Bins tonight</blockquote><p>line one<br>line two</p>");
  assert.equal(renderMarkdown("snake_case_name stays"), "<p>snake_case_name stays</p>");
  assert.equal(renderMarkdown(""), "");
  assert.equal(renderMarkdown(null), "");
});

test("speech skips quotes, code and link addresses", () => {
  assert.equal(speakableText("> quoted\n**Done.** See [the report](https://x.example).\n```\ncode\n```"), "Done. See the report.\n (code)");
});

test("Arty file links and media kinds are recognised", () => {
  assert.equal(artyFilePath("http://192.0.2.13:8443/arty-files/a/b/c.mp4"), "/arty-files/a/b/c.mp4");
  assert.equal(artyFilePath("https://example.com/c.mp4"), null);
  assert.equal(artyFilePath("/arty-files/a/b/c.png?size=2"), "/arty-files/a/b/c.png");
});

test("only the brain's own file link shape counts as an Arty file", () => {
  for (const link of ["/arty-files/../v1/memory", "/arty-files/%2e%2e/v1/x/y", "/arty-files/a/../../v1/models",
    "https://x.example/arty-files/a/b", "/arty-files/a/b/"]) {
    assert.equal(artyFilePath(link), null, link);
  }
  assert.equal(renderMarkdown("![x](/arty-files/../v1/memory)"), "<p>![x](/arty-files/../v1/memory)</p>");
  assert.equal(fileNameFromPath("/arty-files/a/b/my%20notes.pdf"), "my notes.pdf");
  assert.equal(mediaKind("/arty-files/a/b/clip.MOV"), "video");
  assert.equal(mediaKind("/arty-files/a/b/photo.heic?x=1"), "picture");
  assert.equal(mediaKind("/arty-files/a/b/notes.pdf"), null);
  assert.equal(mediaKind("/arty-files/a/b/notes", true), "picture");
});

test("a bare link inside quotes stops before the closing quote", () => {
  assert.equal(renderMarkdown("Open \"https://example.com/a\" now"),
    "<p>Open &quot;<a href=\"https://example.com/a\" target=\"_blank\" rel=\"noopener noreferrer\">https://example.com/a</a>&quot; now</p>");
  assert.equal(renderMarkdown("'https://example.com/b'"),
    "<p>&#39;<a href=\"https://example.com/b\" target=\"_blank\" rel=\"noopener noreferrer\">https://example.com/b</a>&#39;</p>");
  assert.match(renderMarkdown("https://example.com/?a=1&b=2"), /href="https:\/\/example.com\/\?a=1&amp;b=2"/);
});

const TABLE = "Prices:\n| Item | Price |\n|:--|--:|\n| **Tea** | 2 |\n| `a|b` <img src=x onerror=alert(1)> | [x](javascript:alert(1)) |\n\nDone.";

test("a table becomes a real one in its own box that the keyboard can reach", () => {
  const html = renderMarkdown(TABLE);
  assert.match(html, /^<p>Prices:<\/p><div class="table-frame" tabindex="0" role="group" aria-label="Table"><table><thead><tr>/);
  assert.match(html, /<th>Item<\/th><th class="right">Price<\/th><\/tr><\/thead><tbody><tr><td><strong>Tea<\/strong><\/td><td class="right">2<\/td><\/tr>/);
  assert.match(html, /<\/tbody><\/table><\/div><p>Done\.<\/p>$/);
});

test("what stands in a table stays text", () => {
  const html = renderMarkdown(TABLE);
  assert.match(html, /<td><code>a\|b<\/code> &lt;img src=x onerror=alert\(1\)&gt;<\/td><td class="right">\[x\]\(javascript:alert\(1\)\)<\/td>/);
  const attack = renderMarkdown('| <script>alert(1)</script> | "><b onclick=x> |\n|---|---|\n| </td></table><iframe src=x> | x |');
  assert.deepEqual([...attack.matchAll(/<\/?(\w+)/g)].map(([, tag]) => tag).filter((tag) => !["div", "table", "thead", "tbody", "tr", "th", "td"].includes(tag)), []);
});

test("bars without a table under them stay as they are", () => {
  assert.equal(renderMarkdown("yes | no"), "<p>yes | no</p>");
  assert.equal(renderMarkdown("| a | b |\n|---|"), "<p>| a | b |<br>|---|</p>");
});

test("a table that is still being written shows no bars", () => {
  assert.equal(renderMarkdown("Prices:\n| Item | Pr", { isGrowing: true }), "<p>Prices:</p>");
  assert.equal(renderMarkdown("| Item | Price |\n|--", { isGrowing: true }), "");
  assert.equal(renderMarkdown("yes | no", { isGrowing: true }), "<p>yes | no</p>");
});

const PAST_THE_LIMITS = [["columns", `|${"a|".repeat(41)}\n|${"-|".repeat(41)}`], ["rows", `|a|\n|-|\n${"|b|\n".repeat(501)}`],
  ["cells", `|${"a|".repeat(40)}\n|${"-|".repeat(40)}\n${`|${"b|".repeat(40)}\n`.repeat(63)}`]];

test("the phone and the desktop window read the same table from the same words", async () => {
  const { runInNewContext } = await import("node:vm");
  const { readFileSync } = await import("node:fs");
  const desktop = {};
  runInNewContext(`${readFileSync(new URL("../../desktop/app/renderer/markdown.js", import.meta.url), "utf8")}
    read = (text) => { const lines = text.split("\\n"); if (!startsTable(lines, 0)) return null;
      const { block } = readTable(lines, 0); if (block.type !== "table") return null; return JSON.stringify([block.sides, block.head, ...block.rows.map((row) => row.cells)]); };`, desktop);
  const cellsOf = (html) => [...html.matchAll(/<tr>(.*?)<\/tr>/g)].map(([, row]) => [...row.matchAll(/<t[hd](?: class="(\w+)")?>(.*?)<\/t[hd]>/g)]);
  const phone = (text) => {
    const [head, ...rows] = cellsOf(renderMarkdown(text));
    return head ? JSON.stringify([head.map(([, side]) => side ?? ""), ...[head, ...rows].map((row) => row.map(([, , words]) => words))]) : null;
  };
  for (const text of ["| a | b |\n|---|---|\n| 1 | 2 |", "a | b\n:-: | --:\n1 | 2 | 3\n4", "|a|\n|-|\n|x\\|y|\n| |", "| a | b |\n|---|\n| 1 |", "| a |\n| b |", "|a|b|\n|--|--|",
    ...PAST_THE_LIMITS.map(([, written]) => written)]) {
    assert.equal(phone(text), desktop.read(text), text);
  }
});

test("a row with more cells than headings keeps every word, as text", () => {
  const written = "| Command | Use |\n|---|---|\n| cat | show |\n| ls | grep foo | lists |\nAfter";
  assert.equal(renderMarkdown(written), "<p>| Command | Use |<br>|---|---|<br>| cat | show |<br>| ls | grep foo | lists |</p><p>After</p>");
  assert.match(renderMarkdown("| Command | Use |\n|---|---|\n| cat |"), /<table>.*<td>cat<\/td><\/tr>/);
});

test("a table with too many columns, rows or cells stays text", () => {
  for (const [name, written] of PAST_THE_LIMITS) {
    const html = renderMarkdown(written);
    assert.doesNotMatch(html, /<table/, name);
    assert.equal(html.replace(/<br>/g, "\n").replace(/<\/?p>/g, ""), written.trimEnd(), name);
  }
  assert.match(renderMarkdown(`|${"a|".repeat(40)}\n|${"-|".repeat(40)}\n${`|${"b|".repeat(40)}\n`.repeat(20)}`), /<table/);
});

test("an answer of very many small pieces ends as plain text, with every word in its place", () => {
  const pieces = { tables: "|a|\n|-|\n|word|\n\n", items: "- word\n", headings: "# word\n", paragraphs: "word\n\n", codes: "`word` ", lines: "word\n", mixed: "- word\n1. word\n" };
  for (const [name, piece] of Object.entries(pieces)) {
    const written = piece.repeat(20_000);
    const html = renderMarkdown(`Begin **here**\n\n${written}`);
    const [marked, ...plain] = html.split('<p class="plain">');
    assert.ok(marked.match(/<\w/g).length <= 4000, name);
    assert.ok(plain.length > 0 && plain.every((piece) => /^[^<]*<\/p>$/.test(piece) && piece.split("\n").length <= 200), name);
    assert.match(html, /^<p>Begin <strong>here<\/strong><\/p>/, name);
    assert.equal(html.match(/word/g).length, written.match(/word/g).length, name);
  }
  assert.doesNotMatch(renderMarkdown("- a line with **bold** words\n".repeat(1000)), /plain/);
});

const LARGE = 200_000;
const SHORT_MS = 500;
const filled = (piece, end = "") => piece.repeat(Math.ceil(LARGE / piece.length)).slice(0, LARGE) + end;

test("no answer of 200 KB holds the page for half a second", () => {
  const answers = { columns: `|${"a|".repeat(50_000)}\n|${"-|".repeat(50_000)}`, rules: filled("|-|\n", "|a|b|"), pictures: filled("!["), links: filled("[a]("),
    brackets: filled("["), dots: `https://x.example/${filled(".", "x")}`, heading: `# ${filled(" ", "a\rb")}`, stars: filled("*a "), lines: filled("_a **b"), ticks: filled("`a"),
    bars: filled("|"), pairs: filled("a|b\n-|-\n"), addresses: filled("https://a "), newlines: filled("\n"), quotes: filled("\n>"), marks: filled("\n- "), actions: filled("<phone-action>") };
  for (const [name, answer] of Object.entries(answers)) {
    for (const read of [renderMarkdown, speakableText, splitPhoneAction]) {
      const began = performance.now();
      read(answer);
      const tookMs = performance.now() - began;
      assert.ok(tookMs < SHORT_MS, `${name}, ${read.name}: ${Math.round(tookMs)} ms`);
    }
  }
});
