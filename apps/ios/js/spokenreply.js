export class SpokenReply {
  constructor(say) {
    this.say = say;
    this.said = "";
    this.lastBusyLine = 0;
    this.hasBegun = false;
  }

  follow({ speech, partial, busyLine }) {
    if (speech || partial) this.hasBegun = true;
    if (speech) this.sayNewWords(speech);
    else if (!this.hasBegun && busyLine?.id > this.lastBusyLine) {
      this.lastBusyLine = busyLine.id;
      this.say(busyLine.text);
    }
  }

  finish(speech, written) {
    if (speech || !this.said) this.sayNewWords(speech || written);
  }

  sayNewWords(speech) {
    const words = (speech.startsWith(this.said) ? speech.slice(this.said.length) : speech).trim();
    this.said = speech;
    if (words) this.say(words);
  }
}
