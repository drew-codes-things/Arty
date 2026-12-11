'use strict';

function singleFlight(task) {
  let inFlight = null;
  return () => {
    if (!inFlight) inFlight = Promise.resolve(task()).finally(() => { inFlight = null; });
    return inFlight;
  };
}

function isStuck({ now, lastHealthy, startedAt, stuckAfterMs, startupGraceMs }) {
  return now - lastHealthy > stuckAfterMs && now - startedAt > startupGraceMs;
}

module.exports = { singleFlight, isStuck };
