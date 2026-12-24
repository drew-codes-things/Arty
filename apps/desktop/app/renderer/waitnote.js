'use strict';

const WAIT_POLL_MS = 4000;
const WAIT_SECONDS_SHOWN_AS_SECONDS = 90;
const WAIT_SECONDS_PER_MINUTE = 60;

const ANSWER_LATER_HINT = 'Arty may offer to answer later: say yes and the answer shows up under Updates > Later.';

function waitLine(wait) {
  if (wait?.delayed === true && wait.words) return wait.busy === false ? wait.words : `${wait.words} ${ANSWER_LATER_HINT}`;
  if (!wait || wait.busy !== true) return '';
  const seconds = wait.estimate_seconds;
  if (typeof seconds !== 'number' || seconds <= 0) return 'Arty is busy, this may take a while';
  if (seconds <= WAIT_SECONDS_SHOWN_AS_SECONDS) return `Arty is busy, about ${Math.round(seconds)} s`;
  return `Arty is busy, about ${Math.round(seconds / WAIT_SECONDS_PER_MINUTE)} min`;
}

function createWaitWatch({ fetchWait, waiting, isHidden = () => false, show, setTimer, clearTimer }) {
  async function tick() {
    const wait = await fetchWait();
    if (waiting()) show(waitLine(wait));
  }

  const poller = createPoller({
    tick,
    keepGoing: () => waiting() && !isHidden(),
    onError: () => show(''),
    everyMs: WAIT_POLL_MS,
    setTimer,
    clearTimer,
  });

  return {
    start: () => poller.start(),
    stop() {
      poller.stop();
      show('');
    },
  };
}
