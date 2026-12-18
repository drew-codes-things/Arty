'use strict';

const RESULT_CARD_CLASS = 'result-card';
const RESULT_CARD_KINDS = new Set(['diff', 'tests', 'files', 'output', 'proposed']);
const DIFF_LINE_CLASSES = [['+++', 'diff-file'], ['---', 'diff-file'], ['diff ', 'diff-file'], ['@@', 'diff-hunk'],
  ['+', 'diff-added'], ['-', 'diff-removed']];
const FAILED_SUMMARY = /\b(?:fail|failed|failing|failures?|errors?)\b/i;
const MAX_CARDS_PER_TURN = 24;
const MORE_CLASS = 'result-more';
const PROPOSED_NOTE = 'Nothing has been done yet. Say yes, or tap Allow where Arty asks, to go ahead.';

function diffLineClass(line) {
  return (DIFF_LINE_CLASSES.find(([start]) => line.startsWith(start)) || [null, ''])[1];
}

function isResultCard(card) {
  return Boolean(card) && typeof card.id === 'string' && card.id !== '' && RESULT_CARD_KINDS.has(card.kind)
    && typeof card.text === 'string';
}

function textElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.textContent = text;
  return element;
}

function cardHeading(card) {
  const heading = document.createElement('div');
  heading.className = 'result-head';
  heading.append(textElement('b', '', String(card.title || 'Result')), textElement('span', 'result-tool', String(card.tool || '')));
  return heading;
}

function shownLines(card) {
  const block = document.createElement('pre');
  block.className = 'result-text';
  for (const line of card.text.split('\n')) {
    const lineClass = card.kind === 'diff' || card.kind === 'proposed' ? diffLineClass(line) : '';
    block.append(textElement('span', lineClass, `${line}\n`));
  }
  return block;
}

function fileList(items) {
  const list = document.createElement('ul');
  list.className = 'result-files';
  for (const item of items) list.append(textElement('li', '', String(item)));
  return list;
}

function testSummary(summary) {
  return textElement('p', FAILED_SUMMARY.test(summary) ? 'result-summary failed' : 'result-summary passed', summary);
}

function cardBody(card) {
  if (card.kind === 'files' && Array.isArray(card.items) && card.items.length) return [fileList(card.items)];
  const parts = [];
  if (card.kind === 'tests' && card.summary) parts.push(testSummary(String(card.summary)));
  parts.push(shownLines(card));
  if (card.kind === 'proposed') parts.push(textElement('p', 'result-note', PROPOSED_NOTE));
  return parts;
}

function resultCardElement(card) {
  const element = document.createElement('div');
  element.className = `${RESULT_CARD_CLASS} ${card.kind}`;
  element.setAttribute('data-call-id', String(card.call_id || ''));
  element.append(cardHeading(card), ...cardBody(card));
  if (card.cut) element.append(textElement('p', 'result-note', 'Cut short: the full output is longer.'));
  return element;
}

function moreLine(count) {
  return count === 1 ? '1 more result not shown' : `${count} more results not shown`;
}

function createResultCards({ append }) {
  const shown = new Set();
  let turnCards = [];
  let more = null;
  let leftOut = 0;

  function leaveOutOldest() {
    const oldest = turnCards.shift();
    leftOut += 1;
    if (!more) {
      more = textElement('p', MORE_CLASS, '');
      oldest.before(more);
    }
    more.textContent = moreLine(leftOut);
    oldest.remove();
  }

  return {
    beginTurn() {
      turnCards = [];
      more = null;
      leftOut = 0;
    },
    show(card) {
      if (!isResultCard(card) || shown.has(card.id)) return null;
      shown.add(card.id);
      const element = resultCardElement(card);
      append(element);
      turnCards.push(element);
      if (turnCards.length > MAX_CARDS_PER_TURN) leaveOutOldest();
      return element;
    },
    get count() { return shown.size; },
  };
}
