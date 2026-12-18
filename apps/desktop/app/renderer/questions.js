'use strict';

const ANSWER_PAUSE_MS = 1000;
const NEW_QUESTION = 'New question';
const ANSWER_WAITING_CLASS = 'answer-waiting';
const STEP_ANSWERS = [['Allow', true], ['Not now', false]];
const TASK_LABELS = { approve: 'Approve', deny: 'Deny', done: 'Done', cancel: 'Cancel task' };
const ALLOWED_NOTE = '  (allowed)';
const NOT_ALLOWED_NOTE = '  (not allowed)';
const TOO_LATE_NOTE = '  (too late, nothing was done)';
const WITHDRAWN_NOTE = '  (withdrawn when you interrupted, nothing was done)';
const LINK_CARD_CLASS = 'link-ask';
const PAGER_CLASS = 'card-pager';
const PAGER_KEYS = { ArrowLeft: -1, ArrowRight: 1 };
const TYPING_TAGS = new Set(['INPUT', 'TEXTAREA', 'SELECT']);

function createCardPager() {
  let items = [];
  let current = null;
  return {
    sync(next) {
      const previousIndex = Math.max(items.indexOf(current), 0);
      items = [...next];
      if (items.includes(current)) return;
      current = items[Math.min(previousIndex, items.length - 1)] ?? null;
    },
    step(delta) {
      const target = items[items.indexOf(current) + delta];
      if (target !== undefined) current = target;
    },
    isCurrent(item) { return item === current; },
    get count() { return items.length; },
    get position() { return items.indexOf(current) + 1; },
    get label() { return `${items.indexOf(current) + 1} of ${items.length}`; },
    get canGoBack() { return items.indexOf(current) > 0; },
    get canGoForward() { return items.indexOf(current) < items.length - 1; },
  };
}

const pager = createCardPager();
const pendingCards = [];
let arrowKeysListening = false;

function pagerButton(symbol, label, delta) {
  const button = document.createElement('button');
  button.textContent = symbol;
  button.setAttribute('aria-label', label);
  button.addEventListener('click', () => pageCards(delta));
  return button;
}

function pagerBar() {
  const bar = document.createElement('div');
  bar.className = PAGER_CLASS;
  const previous = pagerButton('<', 'Previous question', -1);
  const next = pagerButton('>', 'Next question', 1);
  const count = document.createElement('span');
  count.setAttribute('aria-live', 'polite');
  bar.append(previous, count, next);
  return { element: bar, previous, next, count };
}

function showPendingCards() {
  pager.sync(pendingCards.map((pending) => pending.card));
  const isPaged = pager.count > 1;
  for (const pending of pendingCards) {
    pending.card.hidden = !pager.isCurrent(pending.card);
    pending.bar.element.hidden = !isPaged;
    pending.bar.count.textContent = pager.label;
    pending.bar.previous.setAttribute('aria-disabled', String(!pager.canGoBack));
    pending.bar.next.setAttribute('aria-disabled', String(!pager.canGoForward));
  }
}

function pageCards(delta) {
  pager.step(delta);
  showPendingCards();
}

function isTypingTarget(target) {
  return Boolean(target) && (TYPING_TAGS.has(target.tagName) || target.isContentEditable === true);
}

function pageWithArrowKeys(event) {
  const delta = PAGER_KEYS[event.key];
  if (delta === undefined || pager.count < 2 || isTypingTarget(event.target)) return;
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  pageCards(delta);
}

function listenForArrowKeys() {
  if (arrowKeysListening) return;
  arrowKeysListening = true;
  document.addEventListener('keydown', pageWithArrowKeys);
}

function startPaging(card) {
  const bar = pagerBar();
  card.append(bar.element);
  pendingCards.push({ card, bar });
  listenForArrowKeys();
  showPendingCards();
}

function stopPaging(card) {
  const index = pendingCards.findIndex((pending) => pending.card === card);
  if (index < 0) return;
  const [{ bar }] = pendingCards.splice(index, 1);
  bar.element.remove();
  showPendingCards();
}

function answerGuard(clock = () => Date.now()) {
  let seenAt = null;
  return {
    see() {
      if (seenAt === null) seenAt = clock();
    },
    isReady() {
      return seenAt !== null && clock() - seenAt >= ANSWER_PAUSE_MS;
    },
  };
}

function whenSeen(element, onSeen) {
  if (typeof IntersectionObserver !== 'function') {
    onSeen();
    return;
  }
  const observer = new IntersectionObserver((entries) => {
    if (!entries.some((entry) => entry.isIntersecting)) return;
    observer.disconnect();
    onSeen();
  });
  observer.observe(element);
}

function flashNewQuestion(card, buttons, guard) {
  const flash = document.createElement('span');
  flash.className = 'new-question';
  flash.setAttribute('role', 'status');
  flash.textContent = NEW_QUESTION;
  card.classList.add(ANSWER_WAITING_CLASS);
  card.append(flash);
  buttons.forEach((button) => button.setAttribute('aria-disabled', 'true'));
  whenSeen(card, () => {
    guard.see();
    setTimeout(() => {
      card.classList.remove(ANSWER_WAITING_CLASS);
      flash.remove();
      buttons.forEach((button) => button.removeAttribute('aria-disabled'));
    }, ANSWER_PAUSE_MS);
  });
  return card;
}

function answerButton(label, guard, onPress) {
  const button = document.createElement('button');
  button.textContent = label;
  button.addEventListener('click', () => {
    if (guard.isReady()) onPress();
  });
  return button;
}

function answeredNote(ok) {
  return ok ? ALLOWED_NOTE : NOT_ALLOWED_NOTE;
}

const openQuestions = new Map();

function withdrawOpenQuestions() {
  for (const [card, { actions, question }] of openQuestions) {
    card.classList.add('done');
    actions.remove();
    stopPaging(card);
    question.textContent += WITHDRAWN_NOTE;
  }
  openQuestions.clear();
}

function markWithdrawn(question) {
  question.textContent = question.textContent.replace(/ {2}\((?:not )?allowed\)$/, '') + WITHDRAWN_NOTE;
}

function questionCard(text, onPress) {
  const card = document.createElement('div');
  card.className = 'ask';
  const question = document.createElement('p');
  question.textContent = text;
  const actions = document.createElement('div');
  actions.className = 'actions';
  const guard = answerGuard();
  const buttons = STEP_ANSWERS.map(([label, ok]) => {
    const button = answerButton(label, guard, () => {
      openQuestions.delete(card);
      card.classList.add('done');
      actions.remove();
      stopPaging(card);
      onPress(ok, question);
    });
    if (ok) button.className = 'allow';
    return button;
  });
  actions.append(...buttons);
  card.append(question, actions);
  openQuestions.set(card, { actions, question });
  flashNewQuestion(card, buttons, guard);
  startPaging(card);
  return card;
}

function stepQuestionCard(text, onAnswer) {
  return questionCard(text, async (ok, question) => {
    question.textContent += answeredNote(ok);
    if (await onAnswer(ok) === false) markWithdrawn(question);
  });
}

function linkQuestionCard(text, onAnswer) {
  const card = questionCard(text, async (ok, question) => {
    const isTaken = await onAnswer(ok);
    question.textContent += isTaken ? answeredNote(ok) : TOO_LATE_NOTE;
  });
  card.classList.add(LINK_CARD_CLASS);
  return card;
}

function taskAnswerCard(actions, onAction) {
  const card = document.createElement('div');
  card.className = 'ask';
  const row = document.createElement('div');
  row.className = 'actions';
  const guard = answerGuard();
  const buttons = actions.filter((action) => TASK_LABELS[action]).map((action) => {
    const button = answerButton(TASK_LABELS[action], guard, () => {
      row.remove();
      card.classList.add('done');
      const result = document.createElement('p');
      result.textContent = '…';
      card.append(result);
      onAction(action, result);
    });
    if (action === 'approve' || action === 'done') button.className = 'allow';
    return button;
  });
  row.append(...buttons);
  card.append(row);
  return flashNewQuestion(card, buttons, guard);
}
