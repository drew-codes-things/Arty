'use strict';

const MAX_REASON_CHARS = 500;
const REASON_QUESTIONS = { up: 'What was good about it? (optional)', down: 'What was wrong with it? (optional)' };

function reasonForm(rating, { send, skip }) {
  const form = document.createElement('form');
  form.className = 'rate-reason';
  const label = document.createElement('label');
  const question = document.createElement('span');
  question.textContent = REASON_QUESTIONS[rating];
  const box = document.createElement('textarea');
  box.rows = 2;
  box.maxLength = MAX_REASON_CHARS;
  label.append(question, box);
  const submit = document.createElement('button');
  submit.type = 'submit';
  submit.className = 'text-button';
  submit.textContent = 'Send';
  const leave = document.createElement('button');
  leave.type = 'button';
  leave.className = 'text-button';
  leave.textContent = 'Skip';
  leave.addEventListener('click', skip);
  form.append(label, submit, leave);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const reason = box.value.trim();
    if (!reason) { skip(); return; }
    submit.disabled = true;
    try {
      await send(reason);
    } finally {
      submit.disabled = false;
    }
  });
  return form;
}
