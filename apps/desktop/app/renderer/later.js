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

const LATER_REFRESH_MS = 15000;
const JOB_IN_PROGRESS = ['queued', 'running', 'waiting'];
const JOB_CAN_CANCEL = ['queued', 'running'];
const LATER_ENDED_TEXT = { failed: 'Couldn\'t be answered', cancelled: 'Cancelled', expired: 'Dropped after waiting too long' };

function laterEnded(items) {
  return (items ?? []).filter((item) => item.status in LATER_ENDED_TEXT);
}

function laterStateLine(item) {
  return item.state_words || LATER_ENDED_TEXT[item.status] || laterStatusText(item.status);
}

function canAnswerNext(item) {
  return canCancelLater(item) && item.place > 1;
}

function canCancelJob(job) {
  return JOB_CAN_CANCEL.includes(job.status);
}

function laterStillGoing({ items = [], jobs = [] }) {
  return items.some((item) => LATER_WAITING_STATUSES.includes(item.status)) || jobs.some((job) => JOB_IN_PROGRESS.includes(job.status));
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

function laterFailureText(status, answer) {
  return LATER_FAILURES[status] ?? answer?.error?.message ?? 'Couldn’t reach Arty.';
}

const SHARE_LENGTHS = [
  { label: '1 day', hours: 24 },
  { label: '1 week', hours: 168 },
  { label: '30 days', hours: 720 },
];
const DEFAULT_SHARE_HOURS = 168;
const SHARE_ALREADY_GONE = 404;
const SHARE_HOME_TEXT = 'Only opens on your home network';
const SHARE_REACH_TEXT = { anywhere: 'Works anywhere', home: SHARE_HOME_TEXT };
const SHARE_FAILURES = {
  409: 'Only a finished answer can be shared.',
  429: 'Too many share links are live. Revoke some first.',
  413: 'That answer is too long to share.',
  404: 'That answer is gone.',
};
const SHARE_DATE = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });

function canShareLater(item) {
  return item.status === LATER_ANSWERED_STATUS && Boolean(item.answer);
}

function shareRequest(item, hours) {
  return { kind: 'later', id: item.id, ...(Number.isInteger(hours) ? { hours } : {}) };
}

function shareReachText(reach) {
  return SHARE_REACH_TEXT[reach] ?? SHARE_HOME_TEXT;
}

function shareFailureText(status) {
  return SHARE_FAILURES[status] ?? laterFailureText(status);
}

function shareUntilText(expires) {
  return `Works until ${SHARE_DATE.format(new Date(expires * 1000))}`;
}
