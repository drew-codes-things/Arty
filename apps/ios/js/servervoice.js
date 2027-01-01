const LONGEST_PIECE = 80;
const LONGEST_FIRST_PIECE = 60;
const SHORTEST_FIRST_PIECE = 20;
const CHOICE_KEPT_MS = 5 * 60 * 1000;
const SENTENCE_GAP = /(?<=[.!?][)"'\u201d\u2019]?)\s+/;
const SILENCE = [82, 73, 70, 70, 38, 0, 0, 0, 87, 65, 86, 69, 102, 109, 116, 32, 16, 0, 0, 0, 1, 0, 1, 0, 64, 31, 0, 0, 128, 62, 0, 0, 2, 0, 16, 0, 100, 97, 116, 97, 2, 0, 0, 0, 0, 0];

function cutAt(text, most) {
  const comma = text.lastIndexOf(", ", most - 1);
  if (comma >= SHORTEST_FIRST_PIECE) return comma + 1;
  const space = text.lastIndexOf(" ", most);
  return space > 0 ? space : most;
}

function inShortPieces(sentence, most) {
  const pieces = [];
  let rest = sentence;
  while (rest.length > most) {
    const end = cutAt(rest, most);
    pieces.push(rest.slice(0, end).trim());
    rest = rest.slice(end).trim();
  }
  return rest ? [...pieces, rest] : pieces;
}

export function piecesOf(text, isTheStart) {
  const [first = "", ...others] = text.trim().split(SENTENCE_GAP);
  const end = isTheStart && first.length > LONGEST_FIRST_PIECE ? cutAt(first, LONGEST_FIRST_PIECE) : first.length;
  const opening = [first.slice(0, end), first.slice(end).trim()];
  return [...opening, ...others].flatMap((sentence) => inShortPieces(sentence, LONGEST_PIECE)).filter((piece) => /[\p{L}\p{N}]/u.test(piece));
}

export class ServerVoice {
  constructor({ api, speakOnDevice, makePlayer = () => new Audio(), now = Date.now }) {
    Object.assign(this, { api, speakOnDevice, makePlayer, now, answer: null, player: null, choice: null, endPlaying: null });
  }

  isOffered() {
    if (!this.choice || this.now() - this.choice.at >= CHOICE_KEPT_MS) {
      const choice = { at: this.now(), isMissing: false };
      choice.asked = this.api.speakingVoice().then((state) => Boolean(state.choices?.length)).catch(() => false);
      choice.asked.then((isOffered) => { choice.isMissing = !isOffered; });
      this.choice = choice;
    }
    return this.choice.asked;
  }

  unlock() {
    this.isOffered();
    if (this.choice.isMissing || this.endPlaying) return;
    this.player ??= this.makePlayer();
    this.player.src = URL.createObjectURL(new Blob([new Uint8Array(SILENCE)], { type: "audio/wav" }));
    this.player.play().catch(() => {});
  }

  stop() {
    this.answer?.stopping.abort();
    this.answer = null;
    this.player?.pause();
    this.endPlaying?.();
  }

  async say(text, continues) {
    if (!continues || !this.answer) {
      this.stop();
      this.answer = { name: crypto.randomUUID(), texts: [], pieces: [], next: 0, sounds: new Map(), stopping: new AbortController(), isOnDevice: false, isRunning: false };
    }
    const answer = this.answer;
    answer.texts.push(text);
    if (answer.isOnDevice) return this.speakOnDevice(text, true);
    answer.pieces.push(...piecesOf(text, !answer.pieces.length));
    if (answer.isRunning) return undefined;
    answer.isRunning = true;
    try {
      return await this.run(answer);
    } finally {
      answer.isRunning = false;
    }
  }

  async run(answer) {
    if (!await this.isOffered()) return this.giveToTheDevice(answer);
    while (answer === this.answer && answer.next < answer.pieces.length) {
      const blob = await this.soundOf(answer, answer.next);
      if (answer !== this.answer) return undefined;
      if (!blob) return this.giveToTheDevice(answer);
      answer.sounds.clear();
      answer.next += 1;
      if (answer.next < answer.pieces.length) this.soundOf(answer, answer.next);
      if (!await this.play(blob)) {
        answer.next -= 1;
        return this.giveToTheDevice(answer);
      }
    }
    return undefined;
  }

  soundOf(answer, place) {
    if (!answer.sounds.has(place)) {
      answer.sounds.set(place, this.api.speech(answer.pieces[place], answer.name, answer.stopping.signal).catch((error) => {
        console.warn("Arty's voice didn't answer, so this device speaks:", error.message);
        return null;
      }));
    }
    return answer.sounds.get(place);
  }

  giveToTheDevice(answer) {
    if (answer !== this.answer) return undefined;
    answer.isOnDevice = true;
    answer.stopping.abort();
    const rest = answer.next ? [answer.pieces.slice(answer.next).join(" ")] : answer.texts;
    rest.forEach((text, place) => this.speakOnDevice(text, place > 0));
    return undefined;
  }

  async play(blob) {
    this.player ??= this.makePlayer();
    const address = URL.createObjectURL(blob);
    try {
      return await new Promise((resolve) => {
        this.endPlaying = () => resolve(false);
        this.player.onended = () => resolve(true);
        this.player.onerror = () => resolve(this.player.currentTime > 0);
        this.player.src = address;
        this.player.play().catch(() => resolve(false));
      });
    } finally {
      this.endPlaying = null;
      URL.revokeObjectURL(address);
    }
  }
}
