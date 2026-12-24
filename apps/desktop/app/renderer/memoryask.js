'use strict';

const ORIGINS_PAGE_SIZE = 200;
const NO_ORIGIN = 'No record of where this came from';
const FORGET_FOR_GOOD = 'It goes from every chat and from the history, and can\'t be brought back.';

function forgetFactQuestion(name, fact) {
  return `Forget "${fact}" about ${name}? ${FORGET_FOR_GOOD}`;
}

function forgetNameQuestion(name, count) {
  if (count === 0) return `Forget the name ${name}? ${FORGET_FOR_GOOD}`;
  return `Forget ${name} and ${count === 1 ? 'the 1 fact' : `all ${count} facts`} Arty has under that name? ${FORGET_FOR_GOOD}`;
}

function forgetRecentQuestion(minutes) {
  return `Forget everything Arty learned in the last ${minutes} minutes? This can't be undone.`;
}

function askButton(label, onClick) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'text-button';
  button.textContent = label;
  button.addEventListener('click', onClick);
  return button;
}

function forgetButton(label, name, question, forget) {
  const slot = document.createElement('div');
  slot.className = 'forget-ask';
  const open = askButton(label, () => {
    const yes = askButton('Forget it', () => { yes.disabled = true; return forget(); });
    yes.classList.add('confirm');
    const no = askButton('Keep it', () => { slot.replaceChildren(); open.hidden = false; open.focus(); });
    const text = document.createElement('p');
    text.textContent = question;
    slot.setAttribute('role', 'group');
    slot.setAttribute('aria-label', question);
    slot.replaceChildren(text, yes, no);
    open.hidden = true;
    no.focus();
  });
  open.setAttribute('aria-label', name);
  return { open, slot };
}

function originKey(name, fact) {
  return JSON.stringify([name, fact]);
}

function originSentence(cameFrom) {
  return cameFrom ? cameFrom[0].toUpperCase() + cameFrom.slice(1) : NO_ORIGIN;
}

async function readOrigins(readPage, origins, pageRead, isWanted) {
  let offset = 0;
  while (Number.isInteger(offset) && isWanted()) {
    const page = await readPage(`/memory/facts?limit=${ORIGINS_PAGE_SIZE}&offset=${offset}`);
    for (const item of page.facts ?? []) if (item.fact && 'came_from' in item) origins.set(originKey(item.entity, item.fact), item.came_from);
    pageRead();
    offset = page.next_offset > offset ? page.next_offset : null;
  }
}
