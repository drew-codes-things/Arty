import { h } from "./dom.js";

export const HIDDEN_NOTE = "This holds hidden characters. They are shown as marks like ^[ or [U+202E].";
const UNSEEN = /[\p{Cc}\p{Cf}\p{Co}\p{Cs}\p{Zl}\p{Zp}\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2065\u2800\u3164\ufdd0-\ufdef\ufe00-\ufe0f\uffa0\ufff0-\ufffb\ufffe\uffff\u{16fe4}\u{1d159}\u{e0000}-\u{e0fff}]/u;
const PICTURE = /(?![\0-\x7f\u2800\u{1d159}])[\p{So}\p{Sm}\u203c\u2049\u2139\u3030]/u;
const PICTURE_STYLE = /[\ufe0e\ufe0f]/u;
const SKIN_TONE = /[\u{1f3fb}-\u{1f3ff}]/u;
const KEYCAP = /[0-9#*]/;
const JOINER = "\u200d";
const NON_JOINER = "\u200c";
const CURSIVE_LETTER = /(?=[\p{L}\p{M}])[\u0600-\u077f\u08a0-\u08ff]/u;
const LETTER_WITH_BOTH_JOINERS = /(?=[\p{L}\p{M}])[\u0700-\u074f\u0900-\u0dff\u1000-\u109f\u1780-\u17b3\u17b6-\u17ff]/u;
const LETTERS_OF_ONE_SCRIPT = 0x80;
const FLAG = "\u{1f3f4}";
const FIRST_TAG = 0xe0000;
const LAST_TAG = "\u{e007f}";
const inTags = (region) => [...region].map((sign) => String.fromCodePoint(FIRST_TAG + sign.charCodeAt(0))).join("");
const FLAG_ENDINGS = new Set(["gbeng", "gbsct", "gbwls"].map((region) => inTags(region) + LAST_TAG));
const FLAG_ENDING_LENGTH = 6;
const ENCLOSING_KEYCAP = "\u20e3";
const CARET_SHIFT = 0x40;
const LAST_CARET = 0x1f;
const DELETE = 0x7f;
const HEX = 16;
const HEX_DIGITS = 4;

function isPartOfPicture(letter, before, after) {
  if (PICTURE_STYLE.test(letter)) return PICTURE.test(before) || (KEYCAP.test(before) && after === ENCLOSING_KEYCAP);
  return letter === JOINER && (PICTURE.test(before) || PICTURE_STYLE.test(before) || SKIN_TONE.test(before)) && PICTURE.test(after);
}

function scriptOf(letter) {
  return Math.floor(letter.codePointAt(0) / LETTERS_OF_ONE_SCRIPT);
}

function isBetweenLetters(letter, before, after) {
  if (letter === NON_JOINER && CURSIVE_LETTER.test(before) && CURSIVE_LETTER.test(after)) return true;
  return (letter === JOINER || letter === NON_JOINER) && LETTER_WITH_BOTH_JOINERS.test(before) && LETTER_WITH_BOTH_JOINERS.test(after) && scriptOf(before) === scriptOf(after);
}

function isPartOfFlag(index, letters) {
  const flag = letters.slice(Math.max(0, index - FLAG_ENDING_LENGTH), index).lastIndexOf(FLAG);
  if (flag < 0) return false;
  const start = Math.max(0, index - FLAG_ENDING_LENGTH) + flag + 1;
  return FLAG_ENDINGS.has(letters.slice(start, start + FLAG_ENDING_LENGTH).join(""));
}

function isHidden(letter, index, letters) {
  if (letter === "\n" || letter === "\t" || !UNSEEN.test(letter)) return false;
  const [before, after] = [letters[index - 1] ?? "", letters[index + 1] ?? ""];
  return !isPartOfPicture(letter, before, after) && !isBetweenLetters(letter, before, after) && !isPartOfFlag(index, letters);
}

function markOf(letter) {
  const code = letter.codePointAt(0);
  if (code <= LAST_CARET || code === DELETE) return `^${String.fromCharCode(code ^ CARET_SHIFT)}`;
  return `[U+${code.toString(HEX).toUpperCase().padStart(HEX_DIGITS, "0")}]`;
}

export function marked(text) {
  return [...String(text ?? "")].map((letter, index, letters) => (isHidden(letter, index, letters) ? markOf(letter) : letter)).join("");
}

export function hasHidden(text) {
  return [...String(text ?? "").replaceAll("\r\n", "\n")].some(isHidden);
}

export function hiddenNote(...texts) {
  return texts.some(hasHidden) ? h("p", { class: "notice hidden-note" }, HIDDEN_NOTE) : null;
}
