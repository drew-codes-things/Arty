'use strict';

const STEP_TICK_MS = 500;
const SVG_NAMESPACE = 'http://www.w3.org/2000/svg';
const STEP_ICONS = {
  thinking: '<circle cx="12" cy="12" r="3"/>',
  search: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
  read: '<path d="M4 5h6a2 2 0 0 1 2 2v12a2 2 0 0 0-2-2H4zM20 5h-6a2 2 0 0 0-2 2v12a2 2 0 0 1 2-2h6z"/>',
  calendar: '<path d="M4 6h16v14H4zM4 10h16M8 3v4M16 3v4"/>',
  mail: '<path d="M3 6h18v12H3zM3 7l9 7 9-7"/>',
  memory: '<path d="M6 3h12v18l-6-4-6 4z"/>',
  file: '<path d="M6 3h8l4 4v14H6zM14 3v4h4"/>',
  computer: '<path d="M3 5h18v11H3zM9 20h6M12 16v4"/>',
  code: '<path d="M9 8l-5 4 5 4M15 8l5 4-5 4"/>',
  home: '<path d="M4 11l8-7 8 7v9H4z"/>',
  job: '<path d="M12 4a8 8 0 1 0 8 8M12 8v4l3 2"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  writing: '<path d="M5 19l1-4L16 5l3 3L9 18z"/>',
  other: '<circle cx="12" cy="12" r="7"/>',
  chevron: '<path d="M9 6l6 6-6 6"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
};

function createStepsView({ doc, now, setTimer, clearTimer, openPage, clean }) {
  let open = null;

  function element(tag, className, text) {
    const made = doc.createElement(tag);
    if (className) made.className = className;
    if (text !== undefined) made.textContent = text;
    return made;
  }

  function icon(name, className) {
    const drawn = doc.createElementNS(SVG_NAMESPACE, 'svg');
    drawn.setAttribute('viewBox', '0 0 24 24');
    drawn.setAttribute('aria-hidden', 'true');
    drawn.classList.add(className);
    drawn.innerHTML = STEP_ICONS[name];
    return drawn;
  }

  function button(className, label, onClick) {
    const made = element('button', className);
    made.type = 'button';
    if (label) made.setAttribute('aria-label', label);
    made.addEventListener('click', onClick);
    return made;
  }

  function createLine(startedAt) {
    const line = { list: createStepList(), isRunning: startedAt !== null, startedAt, ms: 0, ticking: null, working: null };
    line.element = button('steps-line', '', () => openPanel(line));
    line.element.setAttribute('aria-haspopup', 'dialog');
    line.words = element('span', 'steps-line-words');
    line.words.setAttribute('aria-hidden', 'true');
    line.label = element('span', 'steps-line-label');
    line.seconds = element('span', 'steps-line-seconds');
    line.words.append(line.label, line.seconds);
    line.element.append(line.words, icon('chevron', 'steps-chevron'));
    return line;
  }

  function setText(shown, text) {
    if (shown.textContent !== text) shown.textContent = text;
  }

  function showWords(line) {
    if (line.isRunning) line.working = nextWorkingLine(line.working, line.list.all(), now());
    const label = line.isRunning ? clean(line.working.label) : thoughtLabel(line.ms);
    setText(line.label, line.isRunning ? `${label}...` : label);
    setText(line.seconds, line.isRunning ? workingSeconds(now() - line.startedAt) : '');
    const spoken = `${label}. Show the steps`;
    if (line.element.getAttribute('aria-label') !== spoken) line.element.setAttribute('aria-label', spoken);
  }

  function redraw(line) {
    showWords(line);
    if (open?.line === line) drawRows();
  }

  function tick(line) {
    const heldFor = line.working.since + STEP_LABEL_STAYS_MS - now();
    line.ticking = setTimer(() => {
      if (!line.isRunning) return;
      showWords(line);
      tick(line);
    }, heldFor > 0 ? Math.min(STEP_TICK_MS, heldFor) : STEP_TICK_MS);
  }

  function start(startedAt, step) {
    if (!readStep(step)) return null;
    const line = createLine(startedAt);
    line.list.take(step);
    showWords(line);
    tick(line);
    return line;
  }

  function stored(timeline) {
    const read = readTimeline(timeline);
    if (!read?.steps.length) return null;
    const line = createLine(null);
    read.steps.forEach((step) => line.list.take(step));
    line.ms = read.ms;
    showWords(line);
    return line;
  }

  function take(line, step) {
    if (line.list.take(step)) redraw(line);
  }

  function finish(line, timeline) {
    if (!line.isRunning) return;
    const read = readTimeline(timeline);
    line.ms = read ? read.ms : now() - line.startedAt;
    line.isRunning = false;
    clearTimer(line.ticking);
    const steps = read?.steps.length ? read.steps : settledSteps(line.list.all());
    line.list = createStepList();
    steps.forEach((step) => line.list.take(step));
    redraw(line);
  }

  function pageItem(page) {
    const item = element('li');
    const holder = page.url ? button('steps-page', '', () => openPage(page.url)) : element('span', 'steps-page');
    holder.append(element('span', 'steps-page-title', clean(page.title)));
    if (page.host) holder.append(element('span', 'steps-page-host', clean(page.host)));
    if (page.url) holder.dataset.key = page.url;
    item.append(holder);
    return item;
  }

  function rowItem(row) {
    const item = element('li', `steps-row ${row.state}`);
    item.dataset.key = row.key;
    const words = element('div', 'steps-words');
    words.append(element('span', 'steps-label', clean(row.label)));
    if (row.note) words.append(element('span', 'steps-note', row.note));
    if (row.detail) words.append(element('span', 'steps-detail', clean(row.detail)));
    if (row.pages.length) {
      const pages = element('ul', 'steps-pages');
      pages.setAttribute('aria-label', 'Pages');
      pages.append(...row.pages.map(pageItem));
      words.append(pages);
    }
    item.append(icon(row.kind, 'steps-icon'), words);
    return item;
  }

  function drawRows() {
    const rows = stepRows(open.line.list.all(), open.line.isRunning);
    const drawing = JSON.stringify(rows);
    if (drawing === open.drawing) return;
    open.drawing = drawing;
    const focused = [...open.rows.querySelectorAll('.steps-page')].find((page) => page === doc.activeElement)?.dataset.key;
    open.rows.replaceChildren(...rows.map(rowItem));
    if (focused === undefined) return;
    ([...open.rows.querySelectorAll('.steps-page')].find((page) => page.dataset.key === focused) ?? open.closer).focus();
  }

  function handleKey(event) {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    close();
  }

  function openPanel(line) {
    if (open) return;
    const sheet = element('div', 'steps-sheet');
    const scrim = element('div', 'steps-scrim');
    scrim.addEventListener('click', close);
    const panel = element('div', 'steps-panel');
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'true');
    panel.setAttribute('aria-labelledby', 'steps-title');
    const head = element('div', 'steps-head');
    const title = element('h2', '', 'Summary');
    title.id = 'steps-title';
    const closer = button('icon-button', 'Close', close);
    closer.append(icon('close', 'steps-close-icon'));
    head.append(title, closer);
    const scroller = element('div', 'steps-scroll');
    scroller.setAttribute('tabindex', '0');
    scroller.setAttribute('role', 'group');
    scroller.setAttribute('aria-label', 'Steps');
    const rows = element('ol', 'steps-list');
    scroller.append(rows);
    panel.append(head, scroller);
    sheet.append(scrim, panel);
    open = { line, sheet, rows, closer, drawing: '' };
    drawRows();
    doc.body.append(sheet);
    doc.getElementById('panel').setAttribute('inert', '');
    doc.addEventListener('keydown', handleKey, true);
    closer.focus();
  }

  function close() {
    if (!open) return;
    const { line, sheet } = open;
    open = null;
    sheet.remove();
    doc.getElementById('panel').removeAttribute('inert');
    doc.removeEventListener('keydown', handleKey, true);
    line.element.focus();
  }

  return { start, stored, take, finish, close };
}
