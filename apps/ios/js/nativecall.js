export const CALL_INSTRUCTIONS = "The user is on a voice call with you and hears your reply read aloud. Answer in one to three short, "
  + "natural spoken sentences. No lists, headings, markdown, emoji or links unless they ask for them.";

export function callBody(api, messages, model, chatId, confidence) {
  const body = api.chatBody(messages, model, chatId, false, confidence);
  return { ...body, arty_spoken: true, messages: [{ role: "system", content: CALL_INSTRUCTIONS }, ...body.messages] };
}
