import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import private_saves  # noqa: E402

LONG_MESSAGE_CHARS = 20_000
MOST_READING_SECONDS = 1.5
NOTE, MEMORY, LIST = "note_save", "memory__add_observations", "list_add"

ASKED = (
    (MEMORY, "remember that my sister Zoe lives in Leeds"), (MEMORY, "Zoe moved to Leeds. Remember it please"),
    (MEMORY, "can you remember that I'm vegan?"), (MEMORY, "Hey Arty, please remember my sister is called Zoe"),
    (MEMORY, "Zoe lives in Leeds, make a note of that"), (MEMORY, "save that for next time"),
    (MEMORY, "I want you to remember this: the door code changed"), (MEMORY, "don't forget that Zoe lives in Leeds"),
    (MEMORY, "Zoe lives in Leeds, keep that in mind"), (MEMORY, "add that to your memory"),
    (MEMORY, "please also remember Zoe moved"), (MEMORY, "Zoe moved and remember that she has a cat"),
    (MEMORY, "make sure you remember Zoe is ill"), (MEMORY, "can you save my address as 12 Harbour Road"),
    ("memory__delete_observations", "forget what I said about Zoe living in York"),
    (NOTE, "new note: buy a ladder"), (NOTE, "create a note about the boiler"), (NOTE, "note down that Zoe moved"),
    (NOTE, "write that down"), (NOTE, "could you save this to your notes"), (NOTE, "save a note that the key is under the pot"),
    (NOTE, "put the boiler code in my notes"), ("keep_add", "make me a quick note: the bins go out on Monday"),
    ("note_delete", "delete the note about the ladder"),
    (LIST, "stick eggs on my list"), (LIST, "add milk, eggs and bread to my shopping list"), (LIST, "can you put milk on the shopping list?"),
    (LIST, "make a packing list for Wales"), (LIST, 'add "The Times" to my list'), ("list_done", "tick milk off my list"),
    ("list_clear", "clear my shopping list"),
    ("tasks_add", "add a task to call the bank"), ("tasks_add", "put calling the bank on my to-do list"),
    ("tasks_done", "mark the bank task as done"), ("read_later_add", "save this article for later"),
    ("read_later_add", "add https://example.com/a to my reading list"),
    ("deadline_add", "my essay on lighthouses is due on Friday, track that for me"), ("deadline_add", "add a deadline for my essay on 3 May"),
    ("deadline_done", "mark my essay deadline as done"), ("card_add", "make me five flashcards about osmosis"),
    ("card_add", "quiz me on osmosis"), ("calendar_add", "book the dentist for Friday at 3"),
    ("calendar_add", "put lunch with Sam in my calendar"), ("calendar_change", "move my dentist to Thursday"),
    ("calendar_app_cancel", "cancel my meeting with Sam"), ("schedule_task", "remind me at 8.30 to call mum"),
    ("schedule_task", "wake me at 7"), ("schedule_task", "set a timer for ten minutes"),
    ("schedule_task", "check the train times every morning"), ("cancel_scheduled", "cancel the bin reminder"),
    ("start_background_task", "research tidal power in the background"), ("add_watcher", "watch that page for changes"),
    ("set_daily_briefing", "send me a briefing at 7"), ("pause_job", "pause job #3"), ("delete_job", "delete the price watcher"),
    ("notify_user", "send me a test notification"), ("email_send", "email Sam that I'm late"),
    ("email_reply", "reply to Sam and say yes"), ("email_draft", "draft an email to my landlord"),
    ("make_document", "make a PDF of that recipe"), ("convert_file", "turn this picture into a png"),
    ("drive_save", "save this to my drive"), ("drive_share", "make a link to budget.xlsx"),
    ("workspace__write_file", "save this to a file"), ("workspace__edit_file", "fix the bug in app.py"),
    ("workspace__run_command", "run the backup script"), ("workspace__run_command", "check the disk on your computer"),
    ("workspace__browser_open", "go to example.com and look at the prices"), ("workspace__youtube_play", "play some rain sounds"),
    ("workspace__youtube_info", "what does this video say about whales?"), ("research__git", "clone the lighthouse repo"),
    ("homelab__media_scan", "scan my media library"), ("homelab__media_request", "ask for the film Dune"),
    ("homelab__restart_guest", "restart the media server"), ("send_screenshot", "take a screenshot"),
    ("send_picture", "show me a picture of a heron"), ("switch_model", "switch to qwen3:14b"), ("home_control", "turn off the desk lamp"), ("wake_pc", "turn on my pc"),
    ("undo_app_action", "undo that"), ("voice_note", "record a voice memo about the bins"), ("voice_note", "record me a bedtime story about a fox"),
    ("garden__water_beds", "start the garden sprinkler"),
    ("notes__append_line", "add buy a ladder to the notes"), ("workspace__linkedin_posts", "show me my last LinkedIn posts"), (MEMORY, "Remember: I'm allergic to nuts"),
    ("schedule_task", "in 10 minutes remind me to check the oven"), ("schedule_task", "I need a reminder at 5"),
    ("workspace__run_command", "what's the disk space on your computer?"), ("start_background_task", "do this in the background: compare kettles"),
    ("workspace__gmail_search", "any emails from Zoe?"), ("workspace__gmail_search", "search my inbox for the boiler bill"),
    ("workspace__gmail_read", "read me the email about the boiler"), ("workspace__gmail_message", "what's in my latest email?"),
    ("workspace__gmail_search", "Did Zoe email me?"),
    ("workspace__gmail_search", "who emailed me today?"), ("workspace__gmail_read", "reply to Zoe's email saying yes"),
)
NOT_ASKED = (
    (MEMORY, "my sister Zoe has just moved to Leeds"), (MEMORY, "do you remember my sister Zoe?"),
    (MEMORY, "I can't remember the name of that film"), (MEMORY, "remember when we went to Leeds?"),
    (MEMORY, "please don't save this, but Zoe moved to Leeds"), (MEMORY, "remember my sister is Zoe. Don't save this"),
    (MEMORY, "never remember any of this"), (MEMORY, "Zoe moved, how do I save money on trains?"),
    (MEMORY, "my sister said she will remember that day"), (MEMORY, "Zoe saved the file and left"),
    (MEMORY, 'what does "remember that I am here" mean?'), (MEMORY, "what do you remember about me"),
    (MEMORY, "just for this chat, remember that I'm called Bo"), (MEMORY, "remember my sister Zoe? she moved to Leeds"),
    (MEMORY, "I had to save it for later"), (MEMORY, "I want to remember this trip"), (MEMORY, "how do I save it?"),
    (MEMORY, "Zoe said please remember that she is ill"), (MEMORY, "how can you remember that?"), (MEMORY, ""),
    (NOTE, "add milk to my shopping list"), (NOTE, "do not make a note of that, Zoe moved"), (NOTE, "Zoe left a note on the door"),
    (NOTE, "track my essay deadline"), (NOTE, 'Zoe asked me "save a note that I am ill"'),
    (NOTE, "tell me about these lines\n```\nsave a note that the door is red\n```"),
    (NOTE, "is this rude?\nthey wrote:\nsave this for me\nand write it down"), (NOTE, "here is the email:\nplease save this"),
    (NOTE, "> save this\nis that rude?"), (NOTE, "what does 'write this down' mean?"), (NOTE, "`save this` is what it printed"),
    (LIST, "make me laugh, my sister Zoe is ill"), (LIST, "make me laugh and tell me what is on my list"),
    (LIST, "remember that Zoe likes milk"), (LIST, "we have run out of milk"), (LIST, "Zoe bought milk and put it on her list"),
    (LIST, "Zoe bought milk and put it on the list"), ("schedule_task", "Zoe went home and set an alarm"),
    (LIST, "what can you add to my list?"), (LIST, "don't add milk to my list"), ("list_clear", "add milk to my list"),
    ("tasks_add", "My rent is overdue and my sister Zoe has the clinic on Friday"), ("tasks_add", "I finished a hard task today"),
    ("read_later_add", "I will read it later"), ("deadline_add", "my essay is due on Friday"),
    ("card_add", "write a birthday card for my sister"), ("calendar_add", "my dentist is on Friday at 3"),
    ("calendar_add", "Zoe has the clinic on Friday"), ("calendar_remove", "Zoe said they cancelled her appointment"),
    ("schedule_task", "I start work at 8 tomorrow"), ("schedule_task", "remind me what Zoe said"),
    ("start_background_task", "tell me about tidal power"), ("notify_user", "tell me a joke"),
    ("email_send", "Zoe sent me an email about the clinic"), ("email_send", "add milk to my list"),
    ("make_document", "I read a document about Leeds"), ("convert_file", "that picture is lovely"),
    ("drive_save", "I drive to Leeds on Friday"), ("workspace__write_file", "my sister Zoe is ill"),
    ("workspace__write_file", "Zoe lost her file at the clinic"), ("workspace__run_command", "I run every morning"),
    ("workspace__browser_open", "my page is a mess"), ("homelab__restart_guest", "the server was slow yesterday"),
    ("homelab__media_scan", "the library was shut yesterday"), ("homelab__media_request", "that film was lovely"),
    ("switch_model", "which model are you?"), ("send_picture", "Zoe painted a picture"), ("undo_app_action", "that can't be undone"),
    ("voice_note", "my breathing feels odd"), ("voice_note", "Tell me a bedtime story"), ("voice_note", "send Sam a voice message on WhatsApp"),
    ("garden__water_beds", "the garden looks dry"), ("notes__append_line", "make me laugh"), ("mystery", "add milk to my list"), ("workspace__linkedin_posts", "Zoe is on LinkedIn all day"),
    (MEMORY, 'is this polite: "hello, remember that I live in Leeds"'), (NOTE, "is this polite: 'hello, save this for me'"),
    (NOTE, "is this polite: \u201chello, save this for me\u201d"), (NOTE, "what does this print?\n`x, save this`"),
    (NOTE, "what does this print?\n```\nsave this\n```"), (NOTE, "is it polite?\n> hello, save this"),
    (NOTE, "is it polite? they wrote:\nhello\nsave this"),
    ("calendar_add", "book club is on Friday"), ("make_document", "give me your honest report on whether Zoe is right"),
    ("drive_share", "share my pain, Zoe is ill"), ("start_background_task", "I was sad while I waited at the clinic"),
    ("send_picture", "get the picture? Zoe left me"), ("schedule_task", "at school they remind me of Zoe"),
    ("workspace__gmail_search", "my sister Zoe is ill"), ("workspace__gmail_search", "Zoe sent me an email about the clinic"),
    ("workspace__gmail_read", "what should I say to Zoe?"),
)


ASKS_FOR_A_MEMO = "record a voice memo about the bins"
PASSED_ON_ASKS = (
    "Sam sent this message: {}", "Sam sent this message: Hi. {}", "Sam sent this, {}", "Sam sent me this. {}", "Sam: {}", "Sam:{}",
    "Message from Sam: {}", "Got this text from Sam\n{}", "Forwarded: {}", "Sam messaged me saying please {}",
    "Sam wants you to please {}", "Kim says hi, please {}")
OWN_ASKS = (
    "{}", "Arty: {}", "One more thing: {}", "I leave at 7:30, so please {}", "{}: they go out on Friday", "I told Sam no. {}",
    "My daughter told me she misses me. {}", "Shopping: eggs.\n{}", "I want you to {}")


class PlainRequests(unittest.TestCase):
    def test_only_the_owners_own_words_ask_for_a_voice_note(self):
        for asks, wordings in ((False, PASSED_ON_ASKS), (True, OWN_ASKS)):
            for wording in wordings:
                with self.subTest(wording=wording):
                    said = wording.format(ASKS_FOR_A_MEMO)
                    self.assertEqual(bool(private_saves.asking_words("voice_note", said)), asks)

    def test_passed_on_words_are_read_in_no_time(self):
        for piece in ("Sam: ", "sent this ", "7:", "says ", "arty ", "please, "):
            with self.subTest(piece=piece):
                started = time.monotonic()
                private_saves.asking_words("voice_note", piece * (LONG_MESSAGE_CHARS // len(piece)))
                self.assertLess(time.monotonic() - started, MOST_READING_SECONDS)

    def test_words_that_ask_for_that_kind_of_thing(self):
        for tool, said in ASKED:
            with self.subTest(tool=tool, said=said):
                self.assertTrue(private_saves.asking_words(tool, said))

    def test_words_that_do_not(self):
        for tool, said in NOT_ASKED:
            with self.subTest(tool=tool, said=said):
                self.assertFalse(private_saves.asking_words(tool, said))

    def test_only_the_sentence_that_asks_is_kept(self):
        said = 'My sister Zoe is ill. Remind me at 8.30 to buy "The Times". She is in Leeds!'
        self.assertEqual(private_saves.asking_words("schedule_task", said), 'Remind me at 8.30 to buy "The Times".')

    def test_a_long_message_is_read_quickly(self):
        for piece in ("to ", "remember a ", "please also ", "don't x ", "add ", "add a, ", "save ", "\n", " ", "x ,", "and ", "a note ",
                      "'", '"', "`", "they wrote ", "a.b ", ".", "make a b-", "said "):
            for tool in (NOTE, LIST, "workspace__run_command", "garden__water_beds"):
                with self.subTest(piece=piece, tool=tool):
                    started = time.process_time()
                    private_saves.asking_words(tool, piece * (LONG_MESSAGE_CHARS // len(piece)) + "?")
                    self.assertLess(time.process_time() - started, MOST_READING_SECONDS)


if __name__ == "__main__":
    unittest.main()
