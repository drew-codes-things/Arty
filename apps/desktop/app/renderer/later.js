'use strict';

const LATER_WAITING_STATUSES = ['waiting', 'answering'];
const LATER_ANSWERED_STATUS = 'done';
const LATER_STATUS_TEXT = {
  waiting: 'Waiting for the GPU to be free',
  answering: 'Answering now',
  done: 'Answered',
};

function laterSections(items) {
  const all = items ?? [];
  return {
    waiting: all.filter((item) => LATER_WAITING_STATUSES.includes(item.status)),
    answered: all.filter((item) => item.status === LATER_ANSWERED_STATUS),
  };
}

function laterStatusText(status) {
  return LATER_STATUS_TEXT[status] ?? status;
}

function canCancelLater(item) {
  return item.status === 'waiting';
}

function laterEmptyText() {
  return 'Nothing waiting. When Arty offers to answer later and you say yes, it shows up here.';
}

const LATER_FAILURES = {
  409: 'Too late to cancel, Arty has started on it.',
  404: 'That question is gone.',
  403: 'Later is switched off on this Arty.',
};

function laterFailureText(status) {
  return LATER_FAILURES[status] ?? 'Couldn’t reach Arty.';
}
