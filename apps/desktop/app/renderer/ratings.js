'use strict';

const RATING_REFUSED_STATUS = 403;
const RATING_MISSING_STATUS = 404;
const RATINGS_OFF_AFTER_REFUSALS = 2;
const RATING_NOTES = {
  missing: 'Arty can’t rate this reply.',
  failed: 'Couldn’t send that.',
};

function replyModelEntry(arty, models, currentId) {
  const id = arty?.model ?? currentId;
  return (models ?? []).find((model) => model.model === id || model.id === id || model.id === `arty/${id}`);
}

function canRate(arty, models, currentId) {
  return !isPrivateModel(replyModelEntry(arty, models, currentId));
}

function ratingNote(outcome) {
  return RATING_NOTES[outcome] ?? '';
}

function createRater({ send, remove }) {
  const refusedReplies = new Set();

  const off = () => refusedReplies.size >= RATINGS_OFF_AFTER_REFUSALS;

  async function rate(request) {
    if (off()) return { outcome: 'refused', id: null };
    let answer;
    try {
      answer = await send(request);
    } catch {
      return { outcome: 'failed', id: null };
    }
    if (answer.status === RATING_REFUSED_STATUS) {
      refusedReplies.add(request.reply);
      return { outcome: 'refused', id: null };
    }
    if (answer.status === RATING_MISSING_STATUS) return { outcome: 'missing', id: null };
    if (answer.status >= 200 && answer.status < 300) return { outcome: 'saved', id: answer.body?.id ?? null };
    return { outcome: 'failed', id: null };
  }

  async function unrate(id) {
    try {
      const status = await remove(id);
      return status === 404 || (status >= 200 && status < 300) ? 'removed' : 'failed';
    } catch {
      return 'failed';
    }
  }

  return { rate, unrate, off };
}
