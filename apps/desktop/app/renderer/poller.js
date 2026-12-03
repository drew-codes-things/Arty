'use strict';

function createPoller({ tick, keepGoing, onError, everyMs, setTimer = setTimeout, clearTimer = clearTimeout }) {
  let timer = null;
  let ticking = false;

  async function run() {
    timer = null;
    ticking = true;
    try {
      await tick();
    } catch (error) {
      onError(error);
    } finally {
      ticking = false;
      if (keepGoing()) timer = setTimer(run, everyMs);
    }
  }

  return {
    start() {
      if (ticking) return Promise.resolve();
      clearTimer(timer);
      return run();
    },
    stop() {
      clearTimer(timer);
      timer = null;
    },
    get active() { return ticking || timer !== null; },
  };
}
