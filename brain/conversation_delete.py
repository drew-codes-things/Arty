import archive
import arty_code_jobs
import bad_time
import later_queue
import memory_facts
import pc_jobs
import picture_store
import ratings
import recall_left_out
import reminder_replies
import spoken_answer
import turn_records
import turns_taken
import unread_time
from api_support import ApiError

NO_SUCH_CONVERSATION = "no such conversation (only chats Arty saved with a chat id can be deleted here)"
STILL_REPLYING = "Arty is still replying in that chat. Stop the reply or wait for it to finish, then delete it."
ARTY_CODE_AT_WORK = "ArtyCode is still working on something from that chat. Cancel it or wait for it to finish, then delete the chat."
PC_AT_WORK = "Your PC is still working on something from that chat. Cancel it or wait for it to finish, then delete the chat."


def delete(config: dict, chat_id: str, held_conversation: str) -> dict:
    key = archive.chat_key(chat_id)
    if not key:
        raise ApiError(404, NO_SUCH_CONVERSATION)
    ratings_removed, marks, cancelled, pc_jobs_removed = [], set(), [], []

    def before_removing(records: list[dict]) -> None:
        if later_queue.is_answering_for_chat(key):
            raise archive.ChatIsReplying(key)
        if pc_jobs.is_at_work_for(key):
            raise ApiError(409, PC_AT_WORK)
        if arty_code_jobs.is_at_work_for(key):
            raise ApiError(409, ARTY_CODE_AT_WORK)
        if own_times := [record["time"] for record in records if bad_time.is_their_own(record)]:
            unread_time.note(max(own_times))
        cancelled.append(later_queue.cancel_for_chat(key))
        pc_jobs_removed.append(pc_jobs.forget_chat(key))
        arty_code_jobs.forget_chat(key)
        ratings_removed.append(ratings.delete_turns(records))
        marks.update(*(recall_left_out.marks_of_saved(record["user"]) for record in records))

    try:
        removed = archive.remove_chat(config, key, before_removing)
    except archive.ChatIsReplying:
        raise ApiError(409, STILL_REPLYING) from None
    replays = turn_records.records.drop_conversation(held_conversation)
    turns_taken.forget_chat(key)
    spoken_answer.last_answers.forget(held_conversation)
    reminder_replies.forget(held_conversation)
    queued = sum(cancelled)
    pictures = picture_store.delete_in_chat(key)
    if not removed and not replays and not queued and not pictures and not sum(pc_jobs_removed):
        raise ApiError(404, NO_SUCH_CONVERSATION)
    with memory_facts.extraction_paused():
        facts = memory_facts.learned_from_messages(marks)
    return {"ok": True, "exchanges_removed": len(removed), "ratings_removed": sum(ratings_removed), "queued_answers_cancelled": queued,
            "pictures_removed": pictures, "pc_jobs_removed": sum(pc_jobs_removed),
            "facts_learned": [{"entity": str(fact.get("about")), "fact": str(fact.get("fact"))} for fact in facts]}
