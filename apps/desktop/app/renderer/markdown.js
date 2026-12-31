'use strict';

const REPLY_LINK_CHARS = 2000;
const REPLY_NESTING = 8;
const REPLY_LANGUAGE = /^[\w+#.-]{1,30}/;
const REPLY_FENCE = /^\s*(`{3,}|~{3,})(.*)$/;
const REPLY_HEADING = /^ {0,3}(#{1,6})\s+(.*)$/;
const REPLY_RULE = /^\s*(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$/;
const REPLY_QUOTE = /^\s*>\s?(.*)$/;
const REPLY_ITEM = /^(\s*)([-*+•]|\d{1,9}[.)])(?:\s+(.*))?$/;
const REPLY_COLUMN = /^:?-+:?$/;
const REPLY_TABLE_COLUMNS = 40;
const REPLY_TABLE_ROWS = 500;
const REPLY_TABLE_CELLS = 2500;
const REPLY_ADDRESS_END = /[.,;:!?'"*_~]$/;
const REPLY_LINK_WORDS_CHARS = 120;
const REPLY_MARKED = /[\\`*_[]|https?:\/\//;
const REPLY_LONG_WORDS_CHARS = 5000;
const REPLY_PIECE_CHARS = 1000;
const REPLY_PIECE_ENDS = ['\n', '. ', ' '];
const REPLY_DRAW_MS = 20;
const REPLY_BLOCKS_READ_AGAIN = 3;
const LINK_WITHOUT_ADDRESS = 'link';
const LINK_NAMES_AN_ADDRESS = 'names-an-address';
const UNSEEN_CHARACTERS = /[\p{Cf}\p{Default_Ignorable_Code_Point}]/gu;
const DOT_IN_BRACKETS = /(?<!\s)\s*[[({<]\s*(?:[.。]|dot)\s*[\])}>]\s*|(?<=\S)[[({<][.。]/giu;
const COLON_IN_BRACKETS = /[[({<]:[\])}>]/g;
const FILE_NAME = /(?<![\p{L}\p{N}./:@_-])(?:(?:readme|changelog|contributing|license|security|todo)\.md|[\w-]+\.(?:txt|js|json|html?|css|csv|pdf|docx?|xlsx?|pptx?|png|jpe?g|ya?ml|toml))(?![\p{L}\p{N}/:@_-]|\.[\p{L}\p{N}])/giu;
const DOT_BEFORE_A_SPACE = /[\p{L}\p{N}]\s*[.。]\s+(?:\p{Ll}{2}|\p{Lu}{2}|\p{Lo}{2}|(?:Com|Net|Org|Info|Io|Co)\b)|[\p{L}\p{N}]\s+[.。]\s+\p{L}{2}/u;
const LOOKS_LIKE_AN_ADDRESS = /(?:^|[\p{L}\p{N}])\s*[.。]\p{L}{2}|\d{1,3}(?:\.\d{1,3}){3}|:\/\/|::|[\p{L}\p{N}]@[\p{L}\p{N}]|\blocalhost\b|^\s*(?:0x[\da-f]+|\d{8,10})\s*$/iu;
const REPLY_WHOLE = /!?\[(?:[^\[\]\n]|\[[^\[\]\n]*\](?!\())*\]\(<?[^()\s<>]*(?:\([^()\s<>]*\)[^()\s<>]*)*>?\)|https?:\/\/[^\s<>"`|]+/g;
const REPLY_INLINE = new RegExp([
  '\\\\(?<escaped>[\\\\`*_\\[\\]()#+.!|>~-])',
  '(?<!`)(?<ticks>`+)(?<code>[^`]+)\\k<ticks>(?!`)',
  '!?\\[(?<label>(?:[^\\[\\]\\n]|\\[[^\\[\\]\\n]*\\](?!\\())*)\\]\\(<?(?<target>[^()\\s<>]*(?:\\([^()\\s<>]*\\)[^()\\s<>]*)*)>?\\)',
  '(?<address>https?:\\/\\/[^\\s<>"`|]+)',
  '\\*\\*\\*(?=[^\\s*])(?<both>[^*\\n]*[^\\s*])\\*\\*\\*',
  '\\*\\*(?=[^\\s*])(?<strong>(?:[^*\\n]|\\*(?!\\*))*[^\\s*]\\*?)\\*\\*',
  '(?<![\\p{L}\\p{N}_])__(?=[^\\s_])(?<strongLine>(?:[^_\\n]|_(?!_))*[^\\s_])__(?![\\p{L}\\p{N}_])',
  '(?<![\\p{L}\\p{N}*])\\*(?=[^\\s*])(?<em>(?:[^*\\n]|\\*\\*(?=[^*\\n]))*[^\\s*])\\*(?![\\p{L}\\p{N}*])',
  '(?<![\\p{L}\\p{N}_])_(?=[^\\s_])(?<emLine>[^_\\n]*[^\\s_])_(?![\\p{L}\\p{N}_])',
].join('|'), 'gu');

function withoutSentenceEnd(address) {
  let end = address.length;
  let open = 0;
  for (const character of address) open += Number(character === '(') - Number(character === ')');
  for (;;) {
    if (address[end - 1] === ')' && open < 0) open += 1;
    else if (!REPLY_ADDRESS_END.test(address.slice(end - 1, end))) return address.slice(0, end);
    end -= 1;
  }
}

function plainText(parts) {
  return parts.map((part) => (typeof part === 'string' ? part : plainText(part.children))).join('');
}

function isExactly(words, address) {
  return words === address.href || `${words}/` === address.href;
}

function namesAnotherAddress(words, address) {
  const read = words.normalize('NFKC').replace(UNSEEN_CHARACTERS, '');
  if (read === address.host) return false;
  const named = read.replace(DOT_IN_BRACKETS, '.').replace(COLON_IN_BRACKETS, ':').replace(FILE_NAME, '');
  return LOOKS_LIKE_AN_ADDRESS.test(named) || DOT_BEFORE_A_SPACE.test(named);
}

function shortWords(parts, room) {
  const kept = [];
  let left = room;
  for (const part of parts) {
    if (left <= 0) return left < 0 ? kept : [...kept, '…'];
    const characters = Array.from(plainText([part]).replace(/\s+/g, ' '));
    if (typeof part !== 'string') kept.push({ ...part, children: shortWords(part.children, left) });
    else kept.push(characters.length > left ? `${characters.slice(0, left).join('')}…` : characters.join(''));
    left -= characters.length;
  }
  return kept;
}

function linkPart(label, target, depth) {
  const address = webAddress(target, REPLY_LINK_CHARS);
  if (!address) return null;
  const link = { tag: 'a', address: address.href };
  const children = label === target ? [label] : inlineParts(label, depth + 1, false);
  const words = plainText(children);
  if (isExactly(words, address)) return { ...link, children };
  if (!SEEN_CHARACTER.test(words)) return { ...link, children: [address.host], isHostAlone: true };
  const className = namesAnotherAddress(words, address) ? LINK_NAMES_AN_ADDRESS : '';
  return { ...link, className, children: shortWords(children, REPLY_LINK_WORDS_CHARS), host: address.host };
}

function inlinePart(found, depth, canLink) {
  const { escaped, code, label, target, address, both, strong, strongLine, em, emLine } = found.groups;
  if (escaped) return { part: escaped };
  if (code) return { part: { tag: 'code', children: [code] } };
  if (label !== undefined) return { part: canLink ? linkPart(label, target, depth) : null };
  if (address) {
    const bare = withoutSentenceEnd(address);
    return { part: canLink ? linkPart(bare, bare, depth) : null, length: bare.length };
  }
  if (both) return { part: { tag: 'strong', children: [{ tag: 'em', children: inlineParts(both, depth + 1, canLink) }] } };
  const isStrong = strong !== undefined || strongLine !== undefined;
  return { part: { tag: isStrong ? 'strong' : 'em', children: inlineParts(strong ?? strongLine ?? em ?? emLine, depth + 1, canLink) } };
}

function inlineParts(text, depth = 0, canLink = true) {
  if (depth > REPLY_NESTING || !REPLY_MARKED.test(text)) return text ? [text] : [];
  const parts = [];
  let plainFrom = 0;
  const pattern = new RegExp(REPLY_INLINE);
  for (let found = pattern.exec(text); found; found = pattern.exec(text)) {
    const { part, length = found[0].length } = inlinePart(found, depth, canLink);
    pattern.lastIndex = found.index + length;
    if (!part) continue;
    if (found.index > plainFrom) parts.push(text.slice(plainFrom, found.index));
    parts.push(part);
    if (part.host) parts.push({ tag: 'span', className: 'link-host', children: [` (${part.host})`] });
    plainFrom = pattern.lastIndex;
  }
  if (plainFrom < text.length) parts.push(text.slice(plainFrom));
  return parts;
}

const isLong = (text) => text.length > REPLY_LONG_WORDS_CHARS;

function pieceLength(text) {
  const ends = REPLY_PIECE_ENDS.map((end) => text.lastIndexOf(end) + end.length);
  return ends.find((length, index) => length > REPLY_PIECE_ENDS[index].length) ?? text.length;
}

function cutBeside(whole, start, cut) {
  if (!whole || whole.from >= cut) return cut;
  return whole.from > start ? whole.from : whole.to;
}

function inlinePieces(text) {
  if (!isLong(text)) return [text];
  const pieces = [];
  const wholes = [...text.matchAll(REPLY_WHOLE)].map((found) => ({ from: found.index, to: found.index + found[0].length }));
  let start = 0;
  while (text.length - start > REPLY_PIECE_CHARS) {
    const cut = start + pieceLength(text.slice(start, start + REPLY_PIECE_CHARS));
    while (wholes[0]?.to <= cut) wholes.shift();
    const end = cutBeside(wholes[0], start, cut);
    pieces.push(text.slice(start, end));
    start = end;
  }
  return [...pieces, text.slice(start)];
}

function tableCells(line) {
  const row = line.trim().replace(/^\|/, '');
  const cells = [];
  let cell = '';
  let inCode = false;
  for (let index = 0; index < row.length; index += 1) {
    if (row[index] === '\\' && row[index + 1] === '|') {
      cell += '|';
      index += 1;
    } else if (row[index] === '|' && !inCode) {
      cells.push(cell.trim());
      cell = '';
    } else {
      if (row[index] === '`') inCode = !inCode;
      cell += row[index];
    }
  }
  if (cell.trim()) cells.push(cell.trim());
  return cells;
}

function columnSide(rule) {
  if (!rule.endsWith(':')) return '';
  return rule.startsWith(':') ? 'center' : 'right';
}

function startsTable(lines, index) {
  if (!lines[index].includes('|') || !lines[index + 1]?.includes('-')) return false;
  const rules = tableCells(lines[index + 1]);
  return rules.length > 0 && rules.every((rule) => REPLY_COLUMN.test(rule)) && tableCells(lines[index]).length === rules.length;
}

function readTable(lines, start) {
  const sides = tableCells(lines[start + 1]).map(columnSide);
  let next = start + 2;
  while (next < lines.length && lines[next].includes('|')) next += 1;
  const head = tableCells(lines[start]);
  const rows = lines.slice(start + 2, next).map((source) => ({ type: 'row', sides, cells: tableCells(source), source }));
  const cells = rows.reduce((count, row) => count + row.cells.length, head.length);
  const isClean = sides.length <= REPLY_TABLE_COLUMNS && rows.length < REPLY_TABLE_ROWS && cells <= REPLY_TABLE_CELLS
    && rows.every((row) => row.cells.length <= sides.length);
  return { block: isClean ? { type: 'table', sides, head, rows } : { type: 'paragraph', text: lines.slice(start, next).join('\n').trim() }, next };
}

function readFence(lines, start) {
  const [, fence, info] = lines[start].match(REPLY_FENCE);
  const indent = lines[start].search(/\S/);
  const isClosing = (line) => line.trim().length >= fence.length && line.trim() === fence[0].repeat(line.trim().length);
  const code = [];
  let next = start + 1;
  while (next < lines.length && !isClosing(lines[next])) {
    const line = lines[next++];
    code.push(line.slice(Math.min(indent, Math.max(0, line.search(/\S|$/)))));
  }
  return { block: { type: 'code', language: info.trim().match(REPLY_LANGUAGE)?.[0] ?? '', code: code.join('\n') }, next: next + 1 };
}

function startsFence(line) {
  const found = line.match(REPLY_FENCE);
  return Boolean(found) && !(found[1][0] === '`' && found[2].includes('`'));
}

function listItem(line) {
  if (REPLY_RULE.test(line)) return null;
  const found = line.match(REPLY_ITEM);
  if (!found) return null;
  const [, space, marker, words = ''] = found;
  const isNumbered = /\d/.test(marker);
  return { indent: space.length, isNumbered, number: isNumbered ? Number.parseInt(marker, 10) : 1, words };
}

function nextWritten(lines, index) {
  while (index < lines.length && !lines[index].trim()) index += 1;
  return index;
}

function* readItem(lines, start, first, depth) {
  const inside = [first.words];
  let next = start + 1;
  while (next < lines.length) {
    const written = nextWritten(lines, next);
    const indent = lines[written]?.search(/\S/) ?? -1;
    if (indent <= first.indent) break;
    while (next < written) inside.push(lines[next++]);
    inside.push(lines[next++].slice(Math.min(indent, first.indent + 2)));
  }
  const blocks = yield* readBlocks(inside, depth + 1);
  const lead = blocks[0]?.type === 'paragraph' ? blocks.shift().text : '';
  return { item: { type: 'item', lead, blocks, source: inside.join('\n') }, next };
}

function* readList(lines, start, depth) {
  const first = listItem(lines[start]);
  const items = [];
  let next = start;
  for (;;) {
    const at = nextWritten(lines, next);
    const item = at < lines.length ? listItem(lines[at]) : null;
    if (!item || item.isNumbered !== first.isNumbered || (items.length && item.indent > first.indent + 1)) break;
    const read = yield* readItem(lines, at, item, depth);
    items.push(read.item);
    next = read.next;
  }
  return { block: { type: 'list', isNumbered: first.isNumbered, from: first.number, items }, next };
}

function* readQuote(lines, start, depth) {
  const inside = [];
  let next = start;
  while (next < lines.length && REPLY_QUOTE.test(lines[next])) inside.push(lines[next++].match(REPLY_QUOTE)[1]);
  return { block: { type: 'quote', blocks: yield* readBlocks(inside, depth + 1) }, next };
}

function headingWords(text) {
  const words = text.trim();
  const lastWord = words.lastIndexOf(' ') + 1;
  return lastWord > 0 && /^#+$/.test(words.slice(lastWord)) ? words.slice(0, lastWord).trim() : words;
}

function endsParagraph(lines, index) {
  const line = lines[index];
  if (!line.trim() || startsFence(line) || REPLY_HEADING.test(line) || REPLY_RULE.test(line) || REPLY_QUOTE.test(line)) return true;
  const item = listItem(line);
  return Boolean(item && item.words && item.number === 1) || startsTable(lines, index);
}

function* readBlock(lines, start, depth) {
  const line = lines[start];
  if (startsFence(line)) return readFence(lines, start);
  const heading = line.match(REPLY_HEADING);
  if (heading) return { block: { type: 'heading', level: heading[1].length, text: headingWords(heading[2]) }, next: start + 1 };
  if (REPLY_RULE.test(line)) return { block: { type: 'rule' }, next: start + 1 };
  if (depth < REPLY_NESTING && REPLY_QUOTE.test(line)) return yield* readQuote(lines, start, depth);
  if (depth < REPLY_NESTING && listItem(line)) return yield* readList(lines, start, depth);
  if (startsTable(lines, start)) return readTable(lines, start);
  let next = start + 1;
  while (next < lines.length && !endsParagraph(lines, next)) next += 1;
  return { block: { type: 'paragraph', text: lines.slice(start, next).join('\n').trim() }, next };
}

function* readBlocks(lines, depth = 0, from = 0) {
  const blocks = [];
  let start = nextWritten(lines, from);
  while (start < lines.length) {
    const { block, next } = yield* readBlock(lines, start, depth);
    blocks.push({ ...block, at: start, source: lines.slice(start, next).join('\n').trimEnd() });
    start = nextWritten(lines, next);
    yield;
  }
  return blocks;
}

function withoutHalfATable(blocks) {
  const last = blocks.at(-1);
  if (last?.type !== 'paragraph') return blocks;
  const lines = last.text.split('\n');
  if (!lines.at(-1).trimStart().startsWith('|')) return blocks;
  const text = lines.slice(0, -1).join('\n');
  return text ? [...blocks.slice(0, -1), { ...last, text, source: text }] : blocks.slice(0, -1);
}

function isSamePart(old, part) {
  return old?.type === part.type && old.source === part.source;
}

const REPLY_GROWING = Object.freeze({
  paragraph: {
    start: ({ text }) => (isLong(text) ? '' : text),
    parts: ({ text }) => (isLong(text) ? inlinePieces(text).map((piece) => ({ type: 'words', source: piece })) : []),
  },
  list: { start: ({ isNumbered, from }) => JSON.stringify([isNumbered, from]), parts: ({ items }) => items },
  item: { start: ({ lead }) => lead, parts: ({ blocks }) => blocks },
  quote: { start: () => '', parts: ({ blocks }) => blocks },
  table: { start: ({ sides, head }) => JSON.stringify([sides, head]), parts: ({ rows }) => rows },
});

function canGrowInto(old, block) {
  const way = REPLY_GROWING[block?.type];
  return Boolean(way) && old?.type === block.type && way.start(old) === way.start(block);
}

function createReplyText({ doc, openPage, copy, hidesAddresses, now, later, keepPlace }) {
  const shown = new WeakMap();
  const waiting = new Set();
  let drawing = null;
  let isResting = false;
  let spentMs = 0;

  function element(tag, children = [], className = '') {
    const node = doc.createElement(tag);
    if (className) node.className = className;
    node.append(...children);
    return node;
  }

  function inlineNode(part) {
    if (typeof part === 'string') return doc.createTextNode(part);
    const children = part.isHostAlone && hidesAddresses() ? [LINK_WITHOUT_ADDRESS] : part.children;
    const node = element(part.tag, children.map(inlineNode), part.className);
    if (part.tag !== 'a') return node;
    node.href = part.address;
    node.title = hidesAddresses() ? '' : part.address;
    node.rel = 'noopener noreferrer';
    node.addEventListener('click', (event) => {
      event.preventDefault();
      openPage(part.address);
    });
    return node;
  }

  const inline = (text) => inlinePieces(text).flatMap((piece) => inlineParts(piece)).map(inlineNode);

  function scrollable(node, name) {
    node.tabIndex = 0;
    node.role = 'group';
    node.ariaLabel = name;
    return node;
  }

  function codeNode({ language, code }) {
    const button = element('button', ['Copy'], 'code-copy');
    button.type = 'button';
    button.addEventListener('click', async () => {
      button.textContent = await copy(code) ? 'Copied' : 'Couldn’t copy';
    });
    const written = scrollable(element('pre', [element('code', [code])]), language ? `Code, ${language}` : 'Code');
    return element('div', [element('div', [element('span', [language]), button], 'code-head'), written], 'code-block');
  }

  function rowNode(cells, sides, tag) {
    return element('tr', cells.map((text, column) => element(tag, inline(text), sides[column])));
  }

  function tableNode({ head, sides }) {
    const table = element('table', [element('thead', [rowNode(head, sides, 'th')]), element('tbody')]);
    return scrollable(element('div', [table], 'table-frame'), 'Table');
  }

  function listNode({ isNumbered, from }) {
    const list = element(isNumbered ? 'ol' : 'ul');
    if (isNumbered) list.start = from;
    return list;
  }

  function startedNode(block) {
    switch (block.type) {
      case 'code': return codeNode(block);
      case 'heading': return element(`h${Math.min(block.level + 2, 6)}`, inline(block.text));
      case 'rule': return element('hr');
      case 'quote': return element('blockquote');
      case 'list': return listNode(block);
      case 'item': return element('li', inline(block.lead));
      case 'table': return tableNode(block);
      case 'row': return rowNode(block.cells, block.sides, 'td');
      case 'words': return element('span', inline(block.source));
      default: return element('p', isLong(block.text) ? [] : inline(block.text));
    }
  }

  function* fill(part) {
    const { block, node } = part;
    const way = REPLY_GROWING[block.type];
    if (way) part.inside = yield* drawParts(block.type === 'table' ? node.querySelector('tbody') : node, part.inside, way.parts(block));
  }

  function* drawParts(holder, before, blocks, putFirst = (node) => holder.append(node)) {
    const firstChanged = blocks.findIndex((block, index) => !isSamePart(before[index]?.block, block));
    const drawn = before.slice(0, firstChanged < 0 ? blocks.length : firstChanged);
    const old = before[drawn.length];
    const isGrowing = canGrowInto(old?.block, blocks[drawn.length]);
    before.slice(drawn.length + Number(isGrowing)).forEach(({ node }) => node.remove());
    if (isGrowing) {
      old.block = blocks[drawn.length];
      yield* fill(old);
      drawn.push(old);
    }
    for (const block of blocks.slice(drawn.length)) {
      const part = { block, node: startedNode(block), inside: [] };
      if (drawn.length) drawn.at(-1).node.after(part.node);
      else putFirst(part.node);
      yield* fill(part);
      drawn.push(part);
      yield;
    }
    return drawn;
  }

  function* drawReply(holder, state) {
    const { isFinished, isAppended } = state;
    const lines = state.text.split(/\r?\n/);
    Object.assign(state, { isChanged: false, isAppended: true });
    const settled = isAppended ? state.drawn.slice(0, -REPLY_BLOCKS_READ_AGAIN).map(({ block }) => block) : [];
    const read = yield* readBlocks(lines, 0, settled.length ? state.drawn[settled.length].block.at : 0);
    const blocks = [...settled, ...(isFinished ? read : withoutHalfATable(read))];
    state.drawn = yield* drawParts(holder, state.drawn, blocks, (node) => holder.prepend(node));
  }

  function* drawWaiting() {
    for (const holder of waiting) {
      const state = shown.get(holder);
      while (state.isChanged) yield* drawReply(holder, state);
      waiting.delete(holder);
    }
  }

  function goOn() {
    isResting = false;
    spentMs = 0;
    if (waiting.size) draw();
  }

  function draw() {
    if (isResting) return;
    const began = now();
    drawing ??= drawWaiting();
    keepPlace(() => {
      let isDone = false;
      while (!isDone && spentMs + now() - began < REPLY_DRAW_MS) isDone = drawing.next().done;
      if (isDone) drawing = null;
    });
    spentMs += now() - began;
    if (spentMs < REPLY_DRAW_MS) return;
    isResting = true;
    later(goOn);
  }

  function change(holder, text, isFinished, isAppended) {
    const state = shown.get(holder) ?? { drawn: [], isAppended: true };
    shown.set(holder, Object.assign(state, { text, isFinished, isAppended: state.isAppended && isAppended, isChanged: true }));
    waiting.add(holder);
    draw();
  }

  return {
    show(holder, text) { change(holder, text, true, false); },
    add(holder, text) { change(holder, this.written(holder) + text, false, true); },
    finish(holder) { change(holder, this.written(holder), true, false); },
    written: (holder) => shown.get(holder)?.text ?? '',
  };
}
