[Arty](../README.md) / [Docs](README.md)

# Showing the steps of a reply

What an app does to say what Arty is doing, "Searching the web... 4s", with a timeline behind it. The fields are in the
[API](API.md) under "The steps of a reply"; `apps/ios` (`js/steps.js`, `js/stepsheet.js`) is a working example.

1. **Ask.** Send `"arty_steps": true` with each chat or chat job. An older brain ignores it.
2. **While it runs.** Show one line, "Thinking... Ns" or the step going on, as [the line](#the-line) says. Take the steps from the stream (`arty.step`, replace by
   `id`) or from each poll of the job (`arty.timeline`). Once there is a step, add a small arrow and make the line a
   button. With no steps, leave it a plain line. A step can lose its words: when a later event with the same `id`, or a later
   poll, has no `label`, `detail`, `results` or `pages`, remove what you showed and keep only a plain word for its `kind` and
   its time.
3. **The sheet.** Title "Summary". One row a step, in the order of their `id`, one without an `id` last: a small dot, or a globe for `search`; `label`; then
   `detail` in grey. A row with `pages` opens to show them. Give `failed` and `waiting` their own colour. While the reply
   runs, end with a coloured dot and "Thinking", and leave out a last running step of kind `thinking`, which says the same.
4. **When it ends.** `arty.timeline` holds the final list. Keep it with the message and show "Thought for Ns" from its
   `ms`, opening the same sheet. If the sheet is open, let it change to the final list. With no steps, show no line.
5. **Coming back.** After a restart or a lost connection, poll the job, or read `timeline` from
   `GET /v1/chat/turns/{id}`. Count the seconds on from its `ms`.

The Android app has no sheet: the same list opens in the chat, under the line. Its finished line sums up what was done, such as
"Read 2 files, ran a command", and "Thought for Ns" is the last row of the list. When all Arty did was think, the line itself
says "Thought for Ns". A list somebody opened stays open when the reply ends.

## Opening a step

A step with `"opens": true` can be opened to see what ran and what came back. Fetch it then, from
`GET /v1/chat/turns/{id}/steps/{step id}`; the [API](API.md) has the format under "Opening a step". Show the sentence, then the
input, then the output, in a fixed-width font and as plain text. With `cut`, say how many lines are missing. With
`cleaned`, say that terminal codes or unseen characters were taken out. While `output` is
`null` and the step runs, fetch it again when the step changes. On a 404, say that the details are no longer kept. The line
below still shows only the `label`.

## The line

The same in every app:

- **Words.** The `label` of the newest step that is `running`, then "...": "Searching the web... 4s". A `waiting` step (an Allow
  card) counts too, but only while it is the last in the list, as it stays there after the reply has gone on. With no such
  step, or no steps at all, "Thinking".
- **Only the `label`**, never the `detail`: the words of a search stay in the list. Plain text on one line. When there is no
  room, cut the label with an ellipsis; the seconds and the arrow always stay.
- **Seconds** are those of the whole answer, not of the step, so the number never jumps back: counted by the app from when the
  reply began, or from the brain's `ms` when that is more.
- **No flicker.** A label stays for about 0.7 seconds before another takes its place, and then the newest one comes, not each
  one between. The end of the reply doesn't wait: "Thought for Ns" is there at once.
- **Words taken back** go at once. A step that lost its words shows the plain word for its `kind`, such as "Search", or "Step"
  for a `kind` you don't know.
- **Screen readers** may be told of a new step, politely. Never tell them the seconds. Don't animate the change.

## Rules

- A text somebody says yes to (a command to allow, its title, a file name, a message to send) is never cleaned. Show every hidden
  character as a mark: `^[` for escape, `[U+202E]` for one that turns the text round. Add a line that says so. The cases both apps
  are tested with are in `apps/ios/tests/fixtures/hidden-text.json`.
- As long as any line of that text has not been in sight, "There is more to read" stands directly above Allow. Decide it from the
  lines as they are laid out, never from the number of letters. While the layout isn't known, act as if there is more.
  Nothing counts as seen before the list has come to rest at its end, nor in a frame that was never drawn.
- Show `label`, `detail` and titles as plain text, never as markup. Open only `http` and `https` addresses, and only on a tap.
- Don't guess steps or fill gaps: what isn't in the list didn't happen.
- Replace a step whole, never merge it with what you had: a step whose words went through Arty's content check and failed, and
  every step of a reply that Arty replaced, comes back with only `id`, `kind`, `state`, `start_ms` and `ms`.
- Accept a `kind` you don't know as `other`, and ignore fields you don't know.
- Never send the steps back to the brain in `messages`.
- The sheet closes with its button, a swipe down, Escape and back; the focus stays inside and returns to the line. Respect
  reduced motion.
