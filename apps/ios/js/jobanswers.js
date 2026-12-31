import { SENDING, UNSURE, WAITING, isHeld, markSent, markUnsure, recoverAfterRestart, withoutItsJob } from "./outbox.js";

const COMPARED = ["content", "rawContent", "failed", "tools", "arty"];
const STARTING = 0;
const NOT_SENT = 1;
const RUNNING = 2;
const LOST = 3;
const FAILED = 4;
const ANSWERED = 5;
const KNOWS_ITS_JOB = 0.5;

const isLine = (message) => message.noRating === true && !("job" in message);
const isReply = (message) => !isLine(message);
const linesOf = ({ rest }) => rest.filter(isLine);
const without = (question, ...names) => Object.fromEntries(Object.entries(question).filter(([name]) => !names.includes(name)));

export function questionId(question) {
  return question.id ?? question.sent ?? question.content;
}

function turnsOf(messages) {
  const turns = [{ question: null, rest: [] }];
  const seen = new Map();
  for (const message of messages) {
    if (message.role !== "user") {
      turns.at(-1).rest.push(message);
      continue;
    }
    const id = questionId(message);
    const place = seen.get(id) ?? 0;
    seen.set(id, place + 1);
    turns.push({ question: message, rest: [], key: `${place} ${id}` });
  }
  return turns;
}

function messagesOf(turns) {
  return turns.flatMap(({ question, rest }) => (question ? [question, ...rest] : rest));
}

function certainReply({ question, rest }) {
  return rest.findLast((message) => isReply(message) && ("job" in message || question?.job === undefined));
}

function isRunning(turn) {
  return Boolean(turn.question?.job) && !turn.question.isLost && !certainReply(turn);
}

function isUnderWay(turn) {
  return isRunning(turn) || (turn.question?.delivery === SENDING && !certainReply(turn));
}

function progressOf(turn) {
  const { question, rest } = turn;
  const reply = certainReply(turn);
  if (reply) return (reply.failed ? FAILED : ANSWERED) + ("job" in reply ? KNOWS_ITS_JOB : 0);
  if (question.isLost) return LOST;
  if (question.job) return RUNNING;
  return isHeld(question) || (!question.delivery && rest.some(isReply)) ? NOT_SENT : STARTING;
}

function triesOf({ tries = 1 }) {
  return tries;
}

function isFurther(one, other) {
  const ahead = triesOf(one.question) - triesOf(other.question);
  return ahead > 0 || (ahead === 0 && progressOf(one) > progressOf(other));
}

function sentByAnOldPage(question, known) {
  const { written, delivery, turnId } = question;
  const askedAgain = (tries) => ({ ...without(withoutItsJob(question), "mayBeDeleted"), tries: tries + 1 });
  if (!written) return known && known.turnId !== turnId ? askedAgain(triesOf(known)) : question;
  if (turnId !== written.turnId) return askedAgain(question.tries);
  if (delivery === (written.delivery ?? undefined)) return question;
  if (written.delivery === UNSURE && delivery === WAITING) return markUnsure(question);
  if (delivery !== UNSURE) return written.delivery === SENDING ? question : askedAgain(question.tries);
  if (written.delivery !== WAITING) return question.job && !question.isLost ? markSent(question) : question;
  if (written.risky) return question;
  return "attempts" in question ? { ...question, delivery: WAITING, risky: false } : askedAgain(question.tries);
}

function withPendingJob(turn, job) {
  const { question } = turn;
  const reply = certainReply(turn);
  if (!job || question.job === job || reply?.job === job || isHeld(question) || (question.delivery === SENDING && question.job === null)) return turn;
  if (reply && !reply.failed) return question.earlierJobs?.includes(job) ? turn : { ...turn, question: { ...question, earlierJobs: [...(question.earlierJobs ?? []), job] } };
  const isAskedAgain = Boolean(question.job || reply);
  return { ...turn, question: { ...withoutItsJob(markSent(question)), tries: triesOf(question) + (isAskedAgain ? 1 : 0), job }, rest: isAskedAgain ? linesOf(turn) : turn.rest };
}

function saysTheSame(one, other) {
  const compared = one.timeline && other.timeline ? [...COMPARED, "timeline"] : COMPARED;
  return one.content === other.content && compared.every((name) => JSON.stringify(one[name]) === JSON.stringify(other[name]));
}

function bestOf(replies) {
  return replies.findLast(({ failed }) => !failed) ?? replies.at(-1);
}

function isOfAnEarlierQuestion(reply, earlier) {
  return !("job" in reply) && earlier.some((other) => other.job && saysTheSame(other, reply));
}

function withoutTheMarkOfAnother(turn, earlier, isOthersJob) {
  const { question, rest } = turn;
  const { delivery, turnId, risky = false } = question.written ?? {};
  if (!delivery || question.delivery || turnId !== question.turnId) return turn;
  const replies = rest.filter(isReply);
  if (!isOthersJob && !(replies.length && replies.every((reply) => isOfAnEarlierQuestion(reply, earlier)))) return turn;
  return { ...turn, question: { ...question, delivery, ...(delivery === WAITING ? { risky, attempts: 0 } : {}) }, rest: linesOf(turn) };
}

function keptReplies({ question, rest }, earlier) {
  const replies = rest.filter(isReply);
  const ofJobs = replies.filter((reply) => "job" in reply);
  if (ofJobs.length) {
    const best = bestOf(ofJobs);
    const answer = best.failed && replies.find((reply) => !("job" in reply) && !reply.failed && !isOfAnEarlierQuestion(reply, earlier));
    return [answer ? { ...answer, job: null } : best];
  }
  if (isHeld(question)) return [];
  if (question.job !== undefined) return [bestOf(replies.filter((reply) => !isOfAnEarlierQuestion(reply, earlier)))].filter(Boolean);
  return question.written && replies.length ? [bestOf(replies)] : replies.filter((reply, place) => place === 0 || !saysTheSame(replies[place - 1], reply));
}

function withoutStrayReplies(turn, earlier) {
  const kept = keptReplies(turn, earlier);
  const [first, ...others] = turn.rest.filter(isReply);
  const placed = others.length < kept.length ? turn.rest : turn.rest.flatMap((message) => (message === first ? kept : isLine(message) ? [message] : []));
  const rest = placed.map((message) => (message.delivery ? without(message, "delivery") : message));
  return { ...turn, question: settledQuestion(turn.question, kept), rest };
}

function settledQuestion(question, [reply]) {
  if (reply && ("job" in reply || question.job === undefined)) return question.delivery ? markSent(question) : question;
  if (question.delivery || !question.written || (question.job && !question.isLost)) return question;
  if (reply && !question.isLost && question.written.delivery !== SENDING) return question;
  if (question.isLost) return reply ? question : { ...question, delivery: UNSURE };
  return { ...question, delivery: SENDING };
}

function isStillWithoutJob({ question, rest }) {
  return question?.delivery === SENDING && question.job === undefined && !rest.some(isReply);
}

function isUnsureAfterAnOpenOne({ question }, earlier) {
  return question.written?.delivery === UNSURE && earlier.some(isStillWithoutJob);
}

function turnOfTheJob(turns, job) {
  const last = turns.at(-1);
  const hasItsOwn = last.question?.job !== job && (isRunning(last) || certainReply(last)?.failed === false);
  return ((hasItsOwn || isHeld(last.question ?? {})) && turns.findLast(isStillWithoutJob)) || last;
}

function readBack(messages, known, { newJob = null, isOthersJob = false } = {}) {
  const stored = turnsOf(messages);
  const withJobOf = (question) => (message) => (question?.job && !message.job ? { ...message, job: question.job } : message);
  const repliesBefore = (turns, place) => turns.slice(0, place).flatMap(({ question, rest }) => rest.map(withJobOf(question)));
  const asked = stored.map((turn, place) => {
    if (!turn.question) return turn;
    const isMarkOfAnother = turn === stored.at(-1) && (isOthersJob || (newJob !== null && isUnsureAfterAnOpenOne(turn, stored.slice(0, place))));
    const own = withoutTheMarkOfAnother(turn, repliesBefore(stored, place), isMarkOfAnother);
    return { ...own, question: sentByAnOldPage(own.question, known.get(questionId(own.question))) };
  });
  const asker = turnOfTheJob(asked, newJob);
  return messagesOf(asked.map((turn, place) => (turn.question ? withoutStrayReplies(withPendingJob(turn, turn === asker ? newJob : null), repliesBefore(stored, place)) : turn)));
}

function withMark(turn) {
  const { question } = turn;
  const isOpen = Boolean(question?.turnId) && (!certainReply(turn) || certainReply(turn).failed);
  if (!question || (!question.written && !isOpen)) return turn;
  const written = { turnId: question.turnId, ...(question.delivery ? { delivery: question.delivery } : {}), ...(question.risky ? { risky: true } : {}) };
  return { ...turn, question: { ...question, tries: triesOf(question), written } };
}

function withLinesOf(turn, other) {
  const isMissing = (line) => !turn.rest.some(({ sent, content }) => sent === line.sent && content === line.content);
  return { ...turn, rest: [...turn.rest, ...linesOf(other).filter(isMissing)] };
}

function withMissingTurns(mine, theirs) {
  const turns = [...mine];
  const placeOf = (key) => turns.findIndex((turn) => turn.key === key);
  for (const [index, turn] of theirs.entries()) {
    if (placeOf(turn.key) >= 0) continue;
    const before = theirs.slice(0, index).findLast(({ key }) => placeOf(key) >= 0);
    turns.splice(placeOf(before.key) + 1, 0, turn);
  }
  return turns;
}

function withLinesBeforeOpenTurns(turns) {
  const placed = [turns[0]];
  for (const turn of turns.slice(1)) {
    const isOpen = !turn.rest.some(isReply) && (isUnderWay(turn) || isHeld(turn.question));
    const before = placed.at(-1);
    if (isOpen) placed[placed.length - 1] = { ...before, rest: [...before.rest, ...turn.rest] };
    placed.push(isOpen ? { ...turn, rest: [] } : turn);
  }
  return placed;
}

function withHeldTurnsLast(turns) {
  const stretches = [[]];
  for (const turn of turns) {
    if (isUnderWay(turn) && !turn.rest.some(isReply)) stretches.push([turn], []);
    else stretches.at(-1).push(turn);
  }
  const rankOf = ({ question }) => [UNSURE, WAITING].indexOf(question?.delivery);
  return stretches.flatMap((stretch) => stretch.toSorted((one, other) => rankOf(one) - rankOf(other)));
}

function withoutDeleted(turns, isDeleted) {
  const kept = [];
  for (const turn of turns) {
    if (turn.question && isDeleted(questionId(turn.question))) kept.push(withLinesOf(kept.pop(), turn));
    else kept.push(turn);
  }
  return kept;
}

function mayStillGoOut(turn) {
  return Boolean(turn.question?.delivery) && !certainReply(turn);
}

function withDoubtOf(turn, twins) {
  const isDoubted = mayStillGoOut(turn) && twins.some(({ question }) => question.mayBeDeleted && triesOf(question) === triesOf(turn.question));
  return isDoubted ? { ...turn, question: { ...turn.question, mayBeDeleted: true } } : turn;
}

function withoutDoubtfulWaiting(turn) {
  return turn.question?.mayBeDeleted && turn.question.delivery === WAITING ? { ...turn, question: markUnsure(turn.question) } : turn;
}

function mergedMessages(mine, theirs, isDeleted) {
  const others = turnsOf(theirs);
  const further = turnsOf(mine).map((turn) => {
    const twin = others.find(({ key }) => key === turn.key);
    if (!twin) return turn;
    return withDoubtOf(turn.question && isFurther(twin, turn) ? withLinesOf(twin, turn) : withLinesOf(turn, twin), [turn, twin]);
  });
  const turns = withoutDeleted(withMissingTurns(further, others), isDeleted).map(withoutDoubtfulWaiting);
  return messagesOf(withHeldTurnsLast(withLinesBeforeOpenTurns(turns)).map(withMark));
}

function branchesOf({ branchId, branchCreated = 0, messages = [], branches = [] }) {
  return [{ id: branchId, created: branchCreated, messages }, ...branches];
}

function twinOfBranch(branch, mine, theirs) {
  const isAtTheSamePlace = (other) => (!branch.id || !other.id) && (branch.created ?? 0) === (other.created ?? 0) && !mine.some(({ id }) => id === other.id);
  return theirs.find(({ id }) => id === branch.id) ?? theirs.find(isAtTheSamePlace);
}

function withPending(conversation, known) {
  const last = turnsOf(conversation.messages).at(-1);
  const isNotYetGiven = !last.question || (last.question.job === undefined && !last.question.delivery && !last.rest.some(isReply));
  const pendingJobId = (isRunning(last) ? last.question.job : isNotYetGiven && conversation.pendingJobId) || null;
  if (pendingJobId === (conversation.pendingJobId ?? null)) return conversation;
  const pendingThinking = known?.pendingJobId === pendingJobId ? known.pendingThinking : conversation.pendingThinking;
  return { ...conversation, pendingJobId, pendingThinking: pendingJobId ? pendingThinking ?? null : null };
}

export function merged(conversation, known, isDeleted = () => false) {
  const theirs = known ? branchesOf(known) : [];
  const mine = branchesOf(conversation);
  const twins = mine.map((branch) => twinOfBranch(branch, mine, theirs));
  const [active, ...others] = mine.map((branch, place) => {
    const twin = twins[place];
    return { ...branch, ...(branch.id ?? twin?.id ? { id: branch.id ?? twin.id } : {}), messages: mergedMessages(branch.messages ?? [], twin?.messages ?? [], isDeleted) };
  });
  const branches = [...others, ...theirs.filter((branch) => !twins.includes(branch))];
  const last = askedLast(conversation);
  const isJobOfDeleted = Boolean(last) && isDeleted(questionId(last));
  return withPending({
    ...conversation, messages: active.messages, ...(active.id ? { branchId: active.id } : {}), ...(branches.length ? { branches } : {}), ...(isJobOfDeleted ? { pendingJobId: null } : {}),
  }, known);
}

function allTurns(conversation) {
  return conversation ? branchesOf(conversation).flatMap(({ messages }) => turnsOf(messages ?? [])) : [];
}

function isJobOf({ question, rest }, job) {
  return [question, ...rest].some((message) => message?.job === job) || Boolean(question?.earlierJobs?.includes(job));
}

function changedQuestions(conversation, change) {
  const changed = (messages = []) => messagesOf(turnsOf(messages).map((turn) => (turn.question ? { ...turn, question: change(turn) } : turn)));
  return { ...conversation, messages: changed(conversation.messages), ...(conversation.branches ? { branches: conversation.branches.map((branch) => ({ ...branch, messages: changed(branch.messages) })) } : {}) };
}

export function withDoubtAboutMissing(known, before, stored) {
  if (!Array.isArray(before.messages) || !allTurns(known).some(mayStillGoOut)) return known;
  const idsIn = (conversation) => new Set(allTurns(conversation).filter(({ question }) => question).map(({ question }) => questionId(question)));
  const [idsBefore, idsNow] = [idsIn(before), idsIn(stored)];
  const isMissing = (id) => idsBefore.has(id) && !idsNow.has(id);
  return changedQuestions(known, (turn) => (mayStillGoOut(turn) && isMissing(questionId(turn.question)) ? { ...turn.question, mayBeDeleted: true } : turn.question));
}

export function holdsDeleted(conversation, isDeleted) {
  return Array.isArray(conversation.messages) && allTurns(conversation).some(({ question }) => question && isDeleted(questionId(question)));
}

export function whole(stored, known = null, isDeleted = () => false) {
  if (!Array.isArray(stored?.messages)) return stored;
  const questions = new Map(allTurns(known).filter(({ question }) => question).map(({ question }) => [questionId(question), question]));
  const job = stored.pendingJobId ?? null;
  const owners = job ? [...allTurns(stored), ...allTurns(known)].filter((turn) => turn.question && isJobOf(turn, job)).map(({ question }) => questionId(question)) : [];
  const last = askedLast(stored);
  const isOthersJob = owners.length > 0 && !(last && owners.includes(questionId(last)));
  const messages = readBack(stored.messages, questions, { newJob: isOthersJob ? null : job, isOthersJob });
  const branches = stored.branches?.map((branch) => ({ ...branch, messages: readBack(branch.messages ?? [], questions) }));
  return merged({ ...stored, messages, ...(isOthersJob ? { pendingJobId: null } : {}), ...(branches ? { branches } : {}) }, known, isDeleted);
}

export function questionsUnderWay(conversation) {
  return allTurns(conversation).filter(isRunning).map(({ question }) => question);
}

export function askedLast({ messages }) {
  return messages.findLast(({ role }) => role === "user");
}

export function turnOf(conversation, asked) {
  return allTurns(conversation).find(({ question }) => question && questionId(question) === questionId(asked)) ?? null;
}

function withTurn(conversation, asked, change) {
  const changed = (messages) => messagesOf(turnsOf(messages).map((turn) => (turn.question && questionId(turn.question) === questionId(asked) ? change(turn) : turn)));
  const isThere = turnOf(conversation, asked) !== null;
  const messages = changed(isThere ? conversation.messages : [...conversation.messages, asked]);
  return { ...conversation, messages, ...(conversation.branches ? { branches: conversation.branches.map((branch) => ({ ...branch, messages: changed(branch.messages ?? []) })) } : {}) };
}

function takesEnd(conversation, { asked, jobId }, isWhole) {
  const turn = turnOf(conversation, asked);
  if (!turn) return true;
  const { question } = turn;
  const reply = certainReply(turn);
  const isOlder = triesOf(asked) < triesOf(question) && !(jobId && question.job === jobId);
  if (reply) return isWhole && (reply.failed === true || (!isOlder && !("job" in reply)));
  if (isWhole && (!isOlder || isHeld(question))) return true;
  return !isOlder && (!isRunning(turn) || question.job === (jobId ?? null));
}

export function withAcknowledged(conversation, { asked }, jobId) {
  const turn = turnOf(conversation, asked);
  const reply = turn && certainReply(turn);
  const isOlder = turn !== null && triesOf(asked) < triesOf(turn.question);
  const isSameTurn = turn?.question.turnId === asked.turnId && !turn.question.job;
  const isRefusedLater = isSameTurn && reply?.failed && !reply.job;
  if (turn && ((reply && !isRefusedLater) || (isOlder && !isSameTurn))) return conversation;
  return withTurn(conversation, asked, ({ question, rest }) => ({
    question: { ...without(markSent(question), "isLost"), job: jobId, tries: triesOf(question) + (isRefusedLater ? 1 : 0) }, rest: isRefusedLater ? linesOf({ rest }) : rest,
  }));
}

export function withReply(conversation, turn, reply) {
  if (!turn.asked) return { ...conversation, messages: [...conversation.messages, reply], pendingJobId: null, pendingThinking: null };
  if (!takesEnd(conversation, turn, !reply.failed)) return null;
  return withTurn(conversation, turn.asked, ({ question, rest }) => {
    const guess = rest.findLast(isReply);
    const isGuessBetter = reply.failed && guess && !guess.failed;
    return { question: without(markSent(question), "isLost"), rest: [isGuessBetter ? { ...guess, job: reply.job } : reply, ...rest.filter(isLine)] };
  });
}

export function withoutReply(conversation, turn, change) {
  if (!turn.asked) return { ...conversation, pendingJobId: null, pendingThinking: null };
  if (!takesEnd(conversation, turn, false)) return null;
  return withTurn(conversation, turn.asked, ({ question, rest }) => {
    const guess = rest.findLast(isReply);
    if (guess) return { question: markSent(question), rest: [{ ...guess, job: turn.jobId ?? null }, ...rest.filter(isLine)] };
    return { question: { ...change(question), ...(turn.jobId ? { job: turn.jobId, isLost: true } : {}) }, rest };
  });
}

export function withoutJob(message) {
  return message.role === "user" ? without(message, "job", "isLost", "earlierJobs", "tries", "written", "mayBeDeleted") : message;
}

export function recovered(conversation) {
  const turns = turnsOf(conversation.messages);
  const last = turns.at(-1);
  const changed = turns.map((turn) => {
    const { question, rest } = turn;
    if (!question || certainReply(turn) || isRunning(turn)) return turn;
    if (question.delivery === SENDING && rest.some(isReply)) return { question: markSent(question), rest };
    const isLeftOpen = turn === last && Boolean(question.turnId) && !question.delivery && rest.length === 0;
    return { question: isLeftOpen ? markUnsure(question) : recoverAfterRestart(question), rest };
  });
  const isSame = changed.every((turn, place) => turn.question === turns[place].question);
  return isSame ? conversation : { ...conversation, messages: messagesOf(changed), pendingJobId: null, pendingThinking: null };
}
