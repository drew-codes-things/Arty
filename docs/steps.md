[Arty](../README.md) / [Docs](README.md)

# Showing the steps of a reply

What an app does to show "Thinking... 9s" with a timeline behind it. The fields are in the
[API](API.md) under "The steps of a reply"; `apps/ios` (`js/steps.js`, `js/stepsheet.js`) is a working example.

1. **Ask.** Send `"arty_steps": true` with each chat or chat job. An older brain ignores it.
2. **While it runs.** Show "Thinking... Ns", counted by the app. Take the steps from the stream (`arty.step`, replace by
   `id`) or from each poll of the job (`arty.timeline`). Once there is a step, add a small arrow and make the line a
   button. With no steps, leave it a plain line. A step can lose its words: when a later event with the same `id`, or a later
   poll, has no `label`, `detail`, `results` or `pages`, remove what you showed and keep only a plain word for its `kind` and
   its time.
3. **The sheet.** Title "Summary". One row a step, in the order given: a small dot, or a globe for `search`; `label`; then
   `detail` in grey. A row with `pages` opens to show them. Give `failed` and `waiting` their own colour. While the reply
   runs, end with a coloured dot and "Thinking", and leave out a last running step of kind `thinking`, which says the same.
4. **When it ends.** `arty.timeline` holds the final list. Keep it with the message and show "Thought for Ns" from its
   `ms`, opening the same sheet. If the sheet is open, let it change to the final list. With no steps, show no line.
5. **Coming back.** After a restart or a lost connection, poll the job, or read `timeline` from
   `GET /v1/chat/turns/{id}`. Count the seconds on from its `ms`.

Rules:

- Show `label`, `detail` and titles as plain text, never as markup. Open only `http` and `https` addresses, and only on a tap.
- Don't guess steps or fill gaps: what isn't in the list didn't happen.
- Replace a step whole, never merge it with what you had: a step whose words went through Arty's content check and failed, and
  every step of a reply that Arty replaced, comes back with only `id`, `kind`, `state`, `start_ms` and `ms`.
- Accept a `kind` you don't know as `other`, and ignore fields you don't know.
- Never send the steps back to the brain in `messages`.
- The sheet closes with its button, a swipe down, Escape and back; the focus stays inside and returns to the line. Respect
  reduced motion.
