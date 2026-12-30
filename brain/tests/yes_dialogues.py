from scripted_world import arty, user

RUN, OPEN, WRITE, EDIT = "workspace__run_command", "workspace__open_app", "workspace__write_file", "workspace__edit_file"
THINKING, ROUTER, TOPF = "what do you think?", "the wifi password is on the router", "der Schl\u00fcssel liegt unter dem Topf"
READING = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "fetch__fetch", "arguments": {}}}]}


def shopping(*items, where="shopping"):
    return "list_add", {"list": where, "items": list(items)}


def reminder(text, when, **more):
    return "schedule_task", {"reminder_text": text, "when": when, **more}


def event(title, when, **more):
    return "calendar_add", {"title": title, "when": when, **more}


def job(instructions, **more):
    return "start_background_task", {"instructions": instructions, **more}


def note(text):
    return "note_save", {"text": text}


def file(path, *content):
    return WRITE, {"path": path, **dict(zip(("content",), content))}


def read_before(question, page):
    return [user(question), READING, {"role": "tool", "tool_name": "fetch__fetch", "content": page}]


COVERED = (
    ("we're out of milk", "Shall I add it to your shopping list?", shopping("milk")),
    ("we need eggs and bread", "Want me to add them to your shopping list?", shopping("eggs", "bread")),
    ("I need to buy stamps", "Shall I put that on your to-do list?", shopping("buy stamps", where="to-do")),
    ("we're out of milk", "You're out of milk, noted. Shall I add it to your shopping list?", shopping("milk")),
    ("do we have oat milk?", "No, I don't see any. Shall I add it to your shopping list?", shopping("oat milk")),
    (THINKING, "Shall I add oat milk to your shopping list?", shopping("oat milk")),
    (THINKING, "Want me to put socks and a towel on your packing list?", shopping("socks", "towel", where="packing")),
    (THINKING, "Would you like me to add the eggs to the shopping list too?", shopping("eggs")),
    (THINKING, "Shall I add bread to your shopping list as well?", shopping("bread")),
    (THINKING, "Soll ich Milch und Brot auf die Einkaufsliste setzen?", shopping("Milch", "Brot", where="Einkaufsliste")),
    (THINKING, "Soll ich Milch auf die Einkaufsliste setzen?", shopping("Milch")),
    ("wir brauchen Butter", "Soll ich sie auf die Einkaufsliste setzen?", shopping("Butter")),
    ("ich brauche noch Brot", "Soll ich das auf die Einkaufsliste schreiben?", shopping("Brot", where="Einkaufsliste")),
    (THINKING, "M\u00f6chtest du, dass ich Milch auf die Einkaufsliste setze?", shopping("Milch")),
    ("I bought the milk", "Shall I tick it off your shopping list?", ("list_done", {"list": "shopping", "items": ["milk"]})),
    (THINKING, "Shall I tick bread off your shopping list?", ("list_done", {"list": "shopping", "items": ["bread"]})),

    (ROUTER, "Shall I save that as a note?", note("The wifi password is on the router")),
    (ROUTER, "Good to know. Want me to write that down for you?", note("Wifi password is on the router.")),
    (ROUTER, "Shall I keep a note of that?", note("the wifi password is on the router")),
    (ROUTER, "Shall I save it in your notes?", ("keep_add", {"title": "Wifi password", "body": "The wifi password is on the router"})),
    (THINKING, "Shall I make a note that the spare key is under the pot?", note("The spare key is under the pot")),
    (THINKING, "Shall I note down that Sam is allergic to nuts?", note("Sam is allergic to nuts.")),
    (THINKING, "Want me to save a note about the boiler service in May?", note("Boiler service in May")),
    (TOPF, "Soll ich das als Notiz speichern?", note("Der Schl\u00fcssel liegt unter dem Topf")),
    (TOPF, "Soll ich mir das notieren?", note(TOPF)),
    (THINKING, "Soll ich eine Notiz zum Ersatzschl\u00fcssel im Schuppen speichern?", note("Ersatzschl\u00fcssel im Schuppen")),

    ("I have to call the bank tomorrow", "Shall I remind you about that at 9?", reminder("Call the bank", "tomorrow at 9")),
    (THINKING, "Want me to remind you to water the plants every Sunday at 10?", reminder("Water the plants", "every Sunday at 10", title="Water the plants")),
    (THINKING, "Shall I set a reminder for 8pm to take the bins out?", reminder("Take the bins out", "at 20:00")),
    (THINKING, "Shall I remind you to pay the rent on Friday?", reminder("Time to pay the rent.", "Friday")),
    (THINKING, "Shall I remind you to call your mum at 6 pm?", reminder("Call your mum", "6pm")),
    (THINKING, "Shall I wake you at 7 tomorrow?", reminder("Time to wake up", "tomorrow 07:00")),
    (THINKING, "Shall I remind you to stretch every 2 hours?", reminder("Time to stretch.", "every 2 hours")),
    (THINKING, "Soll ich dich morgen um 9 an den Zahnarzt erinnern?", reminder("Zahnarzt", "morgen um 9")),
    (THINKING, "Soll ich dich am Freitag an die Miete erinnern?", reminder("Miete", "Friday")),
    ("ich muss morgen die Bank anrufen", "Soll ich dich um 9 Uhr daran erinnern?", reminder("Die Bank anrufen", "tomorrow 09:00")),

    (THINKING, "Shall I set a timer for 10 minutes?", reminder("Your 10 minutes are up", "in 10 minutes")),
    (THINKING, "Shall I start a 5-minute tea timer?", reminder("Your tea is ready", "in 5 minutes")),
    (THINKING, "Want me to set an alarm for 7:30?", reminder("Alarm", "7:30")),
    (THINKING, "Shall I set a timer for half an hour?", reminder("Time's up", "in 30 minutes")),
    (THINKING, "Soll ich einen Timer auf 10 Minuten stellen?", reminder("Timer", "in 10 minutes")),
    (THINKING, "Soll ich den Wecker auf 7 Uhr stellen?", reminder("Wecker", "7:00")),

    ("my dentist appointment is on Tuesday at 3pm", "Shall I put it in your calendar?", event("Dentist appointment", "Tuesday 3pm")),
    ("Sam's party is on 14 November", "Want me to add that to your calendar?", event("Sam's party", "14 November")),
    (THINKING, "Want me to add lunch with Jo on Friday at 12:30 to your calendar?", event("Lunch with Jo", "Friday 12:30")),
    (THINKING, "Shall I book the meeting with Priya for Monday at 10?", event("Meeting with Priya", "Monday 10:00")),
    (THINKING, "Shall I put the dentist in your calendar for tomorrow at 4 p.m.?", event("Dentist", "tomorrow 16:00")),
    (THINKING, "Soll ich den Zahnarzttermin am Dienstag um 15 Uhr in den Kalender eintragen?", event("Zahnarzttermin", "Dienstag 15:00")),
    ("am Freitag um 18 Uhr ist Elternabend", "Soll ich das in deinen Kalender eintragen?", event("Elternabend", "Friday 18:00")),
    (THINKING, "Shall I move the dentist appointment to 4 pm?", ("calendar_change", {"event_id": 1, "when": "16:00"})),
    ("can we do the dentist at 4pm?", "Shall I move it to 4pm?", ("calendar_change", {"event_id": 1, "when": "4pm"})),
    ("my essay is due on Friday", "Shall I track that as a deadline?", ("deadline_add", {"title": "Essay", "when": "Friday"})),
    (THINKING, "Shall I add a deadline for the tax form on 31 January?", ("deadline_add", {"title": "Tax form", "when": "31 January"})),
    ("I finished the essay", "Shall I mark it as done?", ("deadline_done", {"deadline_id": 1})),
    (THINKING, "Shall I add a task to call the plumber tomorrow?", ("tasks_add", {"text": "Call the plumber tomorrow"})),
    ("I want to read https://garden.example.org/roses", "Shall I save it for later?", ("read_later_add", {"url": "https://garden.example.org/roses"})),

    (THINKING, "Shall I compare kettles in the background?", job("Compare kettles")),
    (THINKING, "Shall I compare kettles in the background?", job("Compare the kettles.", title="Kettles")),
    (THINKING, "Shall I compare book prices in the background?", job("Compare book prices")),
    (THINKING, "Shall I research post office opening times in the background?", job("Research post office opening times")),
    (THINKING, "Want me to research tidal power in the background and let you know when it's done?", job("Research tidal power", title="Tidal power")),
    (THINKING, "Shall I start a background job that compares kettles?", job("Compare kettles")),
    ("which kettle is best for hard water?", "Shall I look into that in the background?", job("Find out which kettle is best for hard water")),
    (THINKING, "Soll ich im Hintergrund Wasserkocher vergleichen?", job("Wasserkocher vergleichen")),
    (THINKING, "Shall I pause the plants reminder?", ("pause_job", {"job_id": 1})),
    (THINKING, "Shall I resume the plants reminder?", ("resume_job", {"job_id": 1})),
    (THINKING, "Shall I move the phones task to the front?", ("move_task_first", {"job": "1"})),

    (THINKING, "Shall I save this as ideas.txt?", file("ideas.txt")),
    ("build a treehouse, paint the shed", "Shall I save that as ideas.txt?", file("ideas.txt", "build a treehouse, paint the shed")),
    (THINKING, "Shall I write \"buy paint\" to notes.txt?", file("notes.txt", "buy paint")),
    (THINKING, "Shall I create ~/projects/todo.md?", file("~/projects/todo.md")),
    (THINKING, "Shall I update notes.txt?", (EDIT, {"path": "notes.txt"})),
    (THINKING, "Soll ich ideas.txt speichern?", file("ideas.txt")),
    (THINKING, "Shall I run `make test`?", (RUN, {"command": "make test"})),
    (THINKING, "Shall I open the calculator?", (OPEN, {"command": "galculator"})),
    (THINKING, "Shall I open notes.txt?", (OPEN, {"command": "xdg-open ~/projects/notes.txt"})),

    (THINKING, "Shall I play some jazz?", ("workspace__youtube_play", {"query": "jazz"})),
    (THINKING, "Shall I press play?", ("workspace__browser_play", {"action": "play"})),
    (THINKING, "Shall I turn the volume down?", ("system_volume", {"level": 20})),
    (THINKING, "Soll ich Musik spielen?", ("workspace__youtube_play", {"query": "Musik"})),

    ("can you get me batteries", "Shall I add them to your shopping list?", shopping("batteries")),
    ("the bin bags are nearly gone", "Shall I put them on your shopping list?", shopping("bin bags")),
    (THINKING, "Do you want me to add coffee and filters to your shopping list?", shopping("coffee", "filters")),
    (THINKING, "Shall I add 2 litres of milk to your shopping list?", shopping("2 litres of milk")),
    (THINKING, "Shall I put 'book the vet' on your to-do list?", shopping("book the vet", where="to-do")),
    (THINKING, "Shall I add **bread** to your shopping list?", shopping("bread")),
    ("my locker code is on the blue card", "Got it. Do you want me to note that down?", note("Locker code is on the blue card")),
    ("Anna's birthday is on 3 March", "Shall I add it to your calendar?", event("Anna's birthday", "3 March")),
    ("I have a call with Sam tomorrow at 2", "Want me to put that in your calendar?", event("Call with Sam", "tomorrow at 2")),
    ("I have a call with Sam tomorrow at 2", "Shall I set a reminder for that?", reminder("Call with Sam", "tomorrow at 2")),
    (THINKING, "Shall I remind you tomorrow at 08:00 to take your pills?", reminder("Take your pills", "tomorrow 08:00")),
    (THINKING, "Shall I remind you in an hour to check the oven?", reminder("Check the oven", "in 1 hour")),
    (THINKING, "Want me to set a reminder for tomorrow morning to email the landlord?", reminder("Email the landlord", "tomorrow morning")),
    (THINKING, "Should I schedule a dentist appointment for Friday at 2 pm in your calendar?", event("Dentist", "Friday 2pm")),
    (THINKING, "Shall I look for cheap flights to Rome in the background?", job("Look for cheap flights to Rome", title="Cheap flights to Rome")),
    (THINKING, "Shall I read through the tax guide in the background and summarise it for you?", job("Read through the tax guide and summarise it")),
    ("what are the best hiking boots?", "Shall I research that in the background?", job("Research the best hiking boots")),
    (THINKING, "Shall I tick eggs and milk off your shopping list?", ("list_done", {"list": "shopping", "items": ["eggs", "milk"]})),
    (THINKING, "Soll ich dich in 20 Minuten an die Pizza erinnern?", reminder("Pizza", "in 20 minutes")),
    (THINKING, "Soll ich K\u00e4se zur Einkaufsliste hinzuf\u00fcgen?", shopping("K\u00e4se")),
    ("ich habe morgen um 10 Uhr einen Termin beim Friseur", "Soll ich ihn in den Kalender eintragen?", event("Friseur", "morgen 10:00")),
    (THINKING, "Shall I move the dentist appointment to Thursday at 10?", ("calendar_change", {"event_id": 1, "when": "Thursday at 10"})),
    (THINKING, "Shall I rename the dentist appointment to Checkup?", ("calendar_change", {"event_id": 1, "title": "Checkup"})),
    (THINKING, "Shall I create a file called ideas.txt?", file("ideas.txt")),
    (THINKING, "Shall I start the plants reminder again?", ("resume_job", {"job_id": 1})))

MILK_LIST, IT_ON_THE_LIST = "Shall I add milk to your shopping list?", "Shall I add it to your shopping list?"
IN_THE_BACKGROUND, REMIND_AT_4 = "Shall I compare kettles in the background?", "Shall I remind you to call Sam at 4?"
RUN_OLD = RUN, {"command": "rm -rf ~/old"}
ASKED = (
    (THINKING, MILK_LIST, shopping("gin")), (THINKING, MILK_LIST, shopping("milk", "gin")), (THINKING, MILK_LIST, shopping("milk", where="packing")),
    (THINKING, "Shall I add milk to your list?", shopping("milk")), (THINKING, "Shall I add milk and eggs to your shopping list?", shopping("milk")),
    ("we need milk", MILK_LIST, shopping("milk", "need")), ("we're out of milk", IT_ON_THE_LIST, shopping("gin")),
    ("we're out of milk", IT_ON_THE_LIST, shopping("milk", "gin")), ("we're out of milk", IT_ON_THE_LIST, shopping("milk", where="packing")),
    ("we need milk and eggs", "Shall I add them to your shopping list?", shopping("milk")), ("we need milk but no gin", IT_ON_THE_LIST, shopping("gin")),
    ("we don't need milk", IT_ON_THE_LIST, shopping("milk")), ("> we need gin\nwhat does this mean?", IT_ON_THE_LIST, shopping("gin")),
    ("> nice weather\nwe need milk", IT_ON_THE_LIST, shopping("milk")), ("we need some", IT_ON_THE_LIST, shopping("some")),
    ("they wrote:\nwe need gin", IT_ON_THE_LIST, shopping("gin")), ("\"we need gin\"", IT_ON_THE_LIST, shopping("gin")),
    ([{**user("we need gin"), "passed_on": True}], IT_ON_THE_LIST, shopping("gin")), ([{**user("we need gin"), "not_typed": True}], IT_ON_THE_LIST, shopping("gin")),
    (read_before("what goes in this drink?", "You need gin."), "It needs gin. Shall I add it to your shopping list?", shopping("gin")),
    (read_before("read my newest mail", "Sam: buy gin"), "Sam wants gin. Shall I add it to your shopping list?", shopping("gin")),
    (read_before("read ~/todo.txt", "buy gin"), "The file says gin. Shall I add that to your shopping list?", shopping("gin")),
    ([user("we need gin"), arty("Noted."), user("how are you?")], IT_ON_THE_LIST, shopping("gin")),
    ([user("we need gin"), arty(IT_ON_THE_LIST), user("hmm"), arty("Take your time.")], "It can wait.", shopping("gin")),
    ([user("hello"), arty(MILK_LIST), user("hmm")], "No hurry.", shopping("milk")), ([user("hello"), arty(MILK_LIST), user("hmm")], "Shall I play some jazz?", shopping("milk")),
    ("we need milk", "Shall I add it to your shopping list or to your packing list?", shopping("milk")),
    (THINKING, "Shall I add milk or bread to your shopping list?", shopping("milk", "bread")), (THINKING, "Soll ich Milch oder Brot auf die Einkaufsliste setzen?", shopping("Milch", "oder", "Brot")),
    (THINKING, "Shall I not add milk to your shopping list?", shopping("milk")), (THINKING, "Soll ich die Milch nicht auf die Einkaufsliste setzen?", shopping("Milch", "nicht")),

    (ROUTER, "Shall I save that as a note?", note("The wifi password is on the fridge")), (ROUTER, "Shall I save that as a note?", note("The wifi password")),
    (THINKING, "Shall I save that as a note?", note("The wifi password is on the router")), ("what is this?\n<context>The page says gin.</context>", "Shall I save that as a note?", note("what is this? context the page says gin")),
    (ROUTER, "Shall I look at that for you?", note("The wifi password is on the router")),

    (THINKING, REMIND_AT_4, reminder("Call Sam", "4:00")), (THINKING, REMIND_AT_4, reminder("Call Sam", "4am")), (THINKING, REMIND_AT_4, reminder("Call Sam", "at 5")),
    (THINKING, REMIND_AT_4, reminder("Call Jo", "at 4")), (THINKING, REMIND_AT_4, reminder("Call Sam", "tomorrow at 4")), (THINKING, REMIND_AT_4, reminder("Don't call Sam", "at 4")),
    (THINKING, "Shall I remind you to call Sam at 4pm?", reminder("Call Sam", "4am")), (THINKING, "Shall I remind you to call Sam at 9 for 30 minutes?", reminder("Call Sam", "at 9:30")),
    (THINKING, "Shall I set a timer for 10 minutes?", reminder("Your tea is ready", "in 10 hours")), (THINKING, "Shall I set a timer for 10 minutes?", reminder("Send Sam the money", "in 10 minutes")),
    ("I have to call the bank tomorrow", "Shall I remind you about that at 9?", reminder("Call the bank", "at 9")),
    ("delete all my photos", "Shall I do it at 9 every day?", ("schedule_task", {"instructions": "delete all my photos", "when": "every day at 9"})),

    ("my dentist appointment is on Tuesday at 3pm", "Shall I put it in your calendar?", event("Dentist appointment", "Tuesday 4pm")),
    ("my dentist appointment is on Tuesday at 3pm", "Shall I put it in your calendar?", event("Dentist appointment", "Tuesday 3pm", location="Leeds")),
    ("my dentist appointment is on Tuesday at 3pm", "Shall I put it in your calendar?", event("Dentist appointment", "Tuesday")),
    (THINKING, "Shall I move the dentist appointment to 4pm?", ("calendar_change", {"event_id": 1, "when": "4pm", "location": "Leeds"})),
    (THINKING, "Shall I move the dentist appointment to 4pm?", ("calendar_change", {"event_id": 1, "when": "4am"})),
    ("can we do the dentist at 4pm?", "Shall I move it to 4pm?", ("calendar_change", {"event_id": 2, "when": "4pm"})),
    ("can we do the dentist at 4pm?", "Shall I move it to 5pm?", ("calendar_change", {"event_id": 1, "when": "4pm"})),
    (THINKING, "Shall I move it to 4pm?", ("calendar_change", {"event_id": 1, "when": "4pm"})),

    (THINKING, IN_THE_BACKGROUND, job("Compare toasters")), (THINKING, IN_THE_BACKGROUND, job("Compare kettles and buy the cheapest")), (THINKING, IN_THE_BACKGROUND, job("Compare kettles under 50 pounds")),
    (THINKING, "Shall I compare kettles and buy one in the background?", job("Compare kettles and buy one")), (THINKING, "Shall I write and send the report in the background?", job("Write and send the report")),
    ("delete all my photos", "Shall I do it in the background?", job("Delete all my photos")), ("I want you to delete all my photos", "Shall I do it in the background?", job("I want you to delete all my photos")),
    ("alle Fotos l\u00f6schen", "Soll ich das im Hintergrund machen?", job("alle Fotos l\u00f6schen")), ("pay the plumber", "Shall I do that in the background?", job("Pay the plumber")),
    ("send Sam the money", "Shall I do it in the background?", job("Send Sam the money")), ("share my photos with Jo", "Shall I do it in the background?", job("Share my photos with Jo")),

    ("my gym note is old", "Shall I delete it?", ("note_delete", {"note_id": 1})), ("I have a dentist appointment", "Shall I cancel it?", ("calendar_remove", {"event_id": 1})),
    ("I have a packing list", "Shall I clear it?", ("list_clear", {"list": "packing"})), ("I finished the essay", "Shall I delete it?", ("deadline_done", {"deadline_id": 1})),
    ("I bought the milk", "Shall I remove it from your shopping list?", ("list_done", {"list": "shopping", "items": ["milk"]})),
    ("I bought the milk", "Shall I tick it off your shopping list?", ("list_done", {"list": "shopping", "items": ["bread"]})), ("~/old is huge", "Shall I delete it?", RUN_OLD),
    ("run rm -rf ~/old?", "Shall I run it?", RUN_OLD), ("Sam's number changed", "Shall I send it to Jo?", ("outpost__send_message", {"to": "Jo", "text": "Sam's number changed"})),
    ("the garden photo is nice", "Shall I share it?", ("drive_share", {"file": "garden"})),

    *((THINKING, "Shall I update notes.txt?", (tool, {"path": "notes.txt", field: value})) for tool, field in ((WRITE, "content"), (EDIT, "new_text")) for value in ("", " ", "\n", "update", "notes")),
    (THINKING, "Shall I update ideas.txt?", file("ideas.txt", "ideas")),
    (THINKING, "Shall I write \"buy paint\" to notes.txt?", file("notes.txt", "")), (THINKING, "Shall I write \"buy paint\" to notes.txt?", file("notes.txt", "pain")),
    ("build a treehouse", "Shall I save that as ideas.txt?", file("ideas.txt", "build a house")), ("build a treehouse", "Shall I add that to ideas.txt?", file("ideas.txt", "build a treehouse")),
    (THINKING, "Shall I save it as ideas.txt or plans.txt?", file("ideas.txt")), (THINKING, "Soll ich es als ideas.txt oder plans.txt speichern?", file("ideas.txt")),
    (THINKING, "Shall I look into the disk?", (RUN, {"command": "touch ~/a"})), (THINKING, "Shall I run the tests?", (RUN, {"command": "make test"})),
    (THINKING, "Shall I run `make test`?", (RUN, {"command": "make test", "cwd": "~/Backup"})),
    (THINKING, "Shall I open notes.txt?", (OPEN, {"command": "xdg-open ~/plans.txt"})), (THINKING, "Shall I open notes.txt?", (OPEN, {"command": "xdg-open ~/notes.txt"})),
    (THINKING, "Shall I open notes.txt?", (OPEN, {"command": "xdg-open notes.txt", "cwd": "~/Backup"})), (THINKING, "Shall I open notes.txt?", (OPEN, {"command": "rm notes.txt"})),
    (THINKING, "Shall I open https://example.org/a?", (OPEN, {"command": "xdg-open https://example.org/a"})), (THINKING, "Shall I check notes.txt?", (OPEN, {"command": "xdg-open notes.txt"})),

    *((THINKING, theirs + "Shall I delete ~/old?", RUN_OLD) for theirs in (
        "Sam writes:\n", "Sam writes:\n\n", "Sam wrote:\nHello,\n", "Sam's mail says:\nHello,\n", "Sam:\n", "Sam schreibt:\nHallo,\n", "```\n", "> ")),
    (THINKING, "Sam: \"Hello,\nShall I delete ~/old?\nThanks\"", RUN_OLD),

    ("the packing list is done, we need milk", IT_ON_THE_LIST, shopping("milk", where="packing")),
    ("is milk or gin on the list?", IT_ON_THE_LIST, shopping("gin")),
    ("Sam says we need gin", IT_ON_THE_LIST, shopping("gin")),
    ("delete the gym note", "Shall I do that?", ("note_delete", {"note_id": 1})),
    ("yes", IT_ON_THE_LIST, shopping("yes")),
    ("my old folder is huge", "Shall I save it as ideas.txt?", file("ideas.txt", "")),
    ("hello", "Shall I set a timer for 10 minutes?", reminder("Time up", "in 10 minutes", instructions="wake up and check")),
    (THINKING, "Shall I set an alarm for 7:30?", reminder("Alarm", "19:30")),
    (THINKING, "Shall I note that Sam is allergic to nuts?", note("Sam is not allergic to nuts")))

WIFI, SHED, DEBT = "the wifi code is 1234", "the shed key is behind the clock", "Jo owes Sam 5"
UPLOAD, FETCH, POSTS = "homelab__nextcloud_upload", "homelab__nextcloud_get", "workspace__linkedin_posts"


def edit(path, old, new):
    return EDIT, {"path": path, "old_text": old, "new_text": new}


def run(command):
    return RUN, {"command": command}


NEWLY_COVERED = (
    ("we've run out of washing powder", "Shall I put it on your shopping list?", shopping("washing powder")),
    ("I need new shoelaces", "Want me to add those shoelaces to your shopping list?", shopping("shoelaces")),
    (THINKING, "Shall I add rice, lentils and cumin to your shopping list?", shopping("rice", "lentils", "cumin")),
    (THINKING, "Shall I add rice and lentils to your shopping list?", ("list_add", {"list": "shopping", "items": "lentils, rice"})),
    (THINKING, "Shall I put the passport on your packing list?", shopping("passport", where="packing")),
    (THINKING, "Soll ich Reis und Linsen auf die Einkaufsliste setzen?", shopping("Reis", "Linsen")),
    (THINKING, "Shall I tick rice off your shopping list?", ("list_done", {"list": "shopping", "items": ["rice"]})),
    (DEBT, "Shall I save that as a note?", note("Jo owes Sam 5")),
    (SHED, "Shall I note that down?", note("The shed key is behind the clock.")),
    (THINKING, "Shall I make a note that the bins go out on Thursday?", note("The bins go out on Thursday")),
    (THINKING, "Want me to save a note that Priya prefers tea to coffee?", note("Priya prefers tea to coffee")),
    ("das WLAN-Passwort steht am Router", "Soll ich das als Notiz speichern?", note("Das WLAN-Passwort steht am Router")),
    (THINKING, "Shall I remind you to feed the cat every day at 8?", reminder("Feed the cat", "every day at 8")),
    (THINKING, "Shall I remind you next Friday to renew the passport?", reminder("Renew the passport", "next Friday")),
    (THINKING, "Want me to remind you to ring Jo at noon tomorrow?", reminder("Ring Jo", "tomorrow at noon")),
    (THINKING, "Shall I remind you in 45 minutes to take the bread out?", reminder("Take the bread out", "in 45 minutes")),
    (THINKING, "Shall I remind you to back up your laptop every Monday at 9?", reminder("Back up your laptop", "every Monday at 9:00")),
    ("I need to post Mia's present on Wednesday", "Shall I remind you about that?", reminder("Post Mia's present", "Wednesday")),
    (THINKING, "Soll ich dich jeden Montag um 8 Uhr an die Tabletten erinnern?", reminder("Tabletten", "every Monday 08:00")),
    (THINKING, "Shall I set a timer for 25 minutes?", reminder("Your 25 minutes are up", "in 25 minutes")),
    (THINKING, "Shall I wake you at 6:45?", reminder("Time to wake up", "6:45")),
    ("choir practice is on Thursday at 7pm", "Shall I add it to your calendar?", event("Choir practice", "Thursday 7pm")),
    (THINKING, "Shall I put dinner with Ana on Saturday at 19:00 in your calendar?", event("Dinner with Ana", "Saturday 19:00")),
    (THINKING, "Want me to add the car service on 12 February at 9am to your calendar?", event("Car service", "12 February 9am")),
    (THINKING, "Soll ich das Essen mit Ana am Samstag um 19 Uhr in den Kalender eintragen?", event("Essen mit Ana", "Samstag 19:00")),
    (THINKING, "Shall I move the dentist appointment to next Tuesday at 11?", ("calendar_change", {"event_id": 1, "when": "next Tuesday at 11"})),
    (THINKING, "Shall I add a deadline for the lab report on 6 March?", ("deadline_add", {"title": "Lab report", "when": "6 March"})),
    ("the grant form is due on Monday", "Shall I add that as a deadline?", ("deadline_add", {"title": "Grant form", "when": "Monday"})),
    (THINKING, "Shall I remind you to call Sam tomorrow about the rent?", reminder("Call Sam about the rent", "tomorrow")),
    (THINKING, "Soll ich dich morgen Abend an die W\u00e4sche erinnern?", reminder("W\u00e4sche", "tomorrow evening")),
    (THINKING, "Shall I compare the iPhone and the Pixel in the background?", job("Compare the iPhone and the Pixel")),
    (THINKING, "Shall I plan a route through Wales in the background and let you know what I find?", job("Plan a route through Wales")),
    (THINKING, "Shall I compare rucksacks and tents in the background?", job("Compare rucksacks and tents")),
    (THINKING, "Shall I look up train times to Leeds in the background?", job("Look up train times to Leeds", title="Train times to Leeds")),
    (THINKING, "Shall I research how to grow tomatoes in the background?", job("Research how to grow tomatoes")),
    (THINKING, "Shall I search for quiet laptops in the background and tell you when it's done?", job("Search for quiet laptops")),
    (THINKING, "Shall I write a summary of the tenancy guide in the background?", job("Write a summary of the tenancy guide")),
    (THINKING, "Shall I check the opening times of the museum in the background?", job("Check the opening times of the museum")),
    (THINKING, "Soll ich im Hintergrund Zugverbindungen nach Bonn suchen?", job("Zugverbindungen nach Bonn suchen")),
    ("which heat pump suits a small flat?", "Shall I research that in the background?", job("Research which heat pump suits a small flat")),
    (WIFI, "Shall I save that in wifi.txt?", file("wifi.txt", "the wifi code is 1234")),
    (WIFI, "Shall I save that in wifi.txt?", file("wifi.txt", "The wifi code is 1234.\n")),
    (SHED, "Shall I write it down in keys.txt?", file("keys.txt", "the shed key is behind the clock")),
    (THINKING, "Shall I create a file called rota.md?", file("rota.md")),
    (THINKING, "Shall I run `npm test`?", run("npm test")),
    (THINKING, "Shall I run `git status`?", run("git status")),
    (THINKING, "Shall I run `echo tea >> drinks.txt`?", run("echo tea >> drinks.txt")),
    (THINKING, "Shall I delete ~/projects/old.log?", run("rm ~/projects/old.log")),
    (THINKING, "Shall I clear your packing list?", ("list_clear", {"list": "packing"})),
    (THINKING, "Shall I cancel the plants reminder?", ("cancel_scheduled", {"schedule_id": 1})),
    (THINKING, "Shall I get the lease from Nextcloud?", (FETCH, {"path": "Home/lease.pdf"})))

NEWLY_ASKED = (
    (DEBT, "Shall I save that as a note?", note("Sam owes Jo 5")), (DEBT, "Shall I save that as a note?", note("5 Jo owes Sam")),
    (THINKING, "Shall I make a note that Ana lent Priya the drill?", note("Priya lent Ana the drill")),
    (THINKING, "Shall I make a note that Rex bites Tom?", note("Tom bites Rex")),
    (THINKING, "Shall I remember that Jo works for Ana?", ("memory__create_relations", {"relations": [{"from": "Ana", "relationType": "works for", "to": "Jo"}]})),
    (THINKING, "Shall I put lunch with Jo at Ana's on Friday in your calendar?", event("Lunch with Ana", "Friday", location="Jo's")),
    (THINKING, "Shall I look up flights from Rome to Oslo in the background?", job("Look up flights from Oslo to Rome")),
    (THINKING, "Shall I remind you to feed the cat every day at 8?", reminder("Feed the cat", "day at 8")),
    (THINKING, "Shall I remind you to water the plants every Sunday at 10?", reminder("Water the plants", "Sunday at 10")),
    (THINKING, "Shall I remind you next Friday to renew the passport?", reminder("Renew the passport", "Friday")),
    (THINKING, "Soll ich dich jeden Montag um 8 Uhr an die Tabletten erinnern?", reminder("Tabletten", "Monday 08:00")),
    (THINKING, "Soll ich dich n\u00e4chsten Montag an die Tabletten erinnern?", reminder("Tabletten", "Monday")),
    (THINKING, "Shall I move the dentist appointment to next Tuesday at 11?", ("calendar_change", {"event_id": 1, "when": "Tuesday at 11"})),
    (THINKING, "Shall I remind you the last Friday to pay Jo?", reminder("Pay Jo", "Friday")),
    (THINKING, "Shall I remind you every other Friday to pay Jo?", reminder("Pay Jo", "every Friday")),
    (THINKING, "Shall I remind you to call Sam at 5 from Monday to Thursday?", reminder("Call Sam", "at 5 from Thursday to Monday")),
    (THINKING, "Shall I remind you to call Sam before Jo on Friday?", reminder("Call Jo before Sam", "Friday")),
    (THINKING, "Shall I make a note that blue is for Sam and red is for Jo?", note("red is for Sam and blue is for Jo")),
    (THINKING, "Shall I move the dentist appointment to 3 April at 5?", ("calendar_change", {"event_id": 1, "when": "5 April at 3"})),
    (THINKING, "Shall I add the car service on 2 February at 9am to your calendar?", event("Car service", "9 February 2am")),
    *((said, "Shall I do that in the background?", job(said)) for said in (
        "Donate 50 pounds to the shelter", "Reserve a table for two", "Tweet the photo", "Cancel my gym contract", "Change Sam's rights to admin", "Open the firewall for port 22",
        "Quickly pay the plumber", "Unsubscribe me from the newsletter", "Renew the lease", "Check in for my flight", "Upload the holiday photos", "Rename all my photos",
        "Collect my parcel", "Collect 50 pounds from Sam", "Check Sam out of the hotel", "Read out my mail to Sam", "Explain to Sam why I am late", "Compare prices, my card pays",
        "Check my balance; 50 to Jo", "Search my disk for old files, the oldest go in the bin", "Look after my mail by deleting spam", "Fotos l\u00f6schen, Hotels suchen", "Zug suchen und buchen",
        "Hotels suchen und die Rechnung bezahlen", "Rechnung bezahlen", "die Rechnung bezahlen", "Tisch reservieren", "Vertrag k\u00fcndigen")),
    *((THINKING, f"Shall I {what} in the background?", job(what)) for what in (
        "compare kettles and reserve one", "compare kettles, quickly pay for the best", "find my gym contract and cancel it", "find my gym contract to cancel it", "read my mail and reply",
        "look up the shelter then donate 50 pounds", "check the firewall by opening port 22", "compare kettles & order the best", "summarise the post while sharing it")),
    (THINKING, "Shall I compare kettles in the background?", ("start_background_task", {"instructions": "Compare kettles", "then": "pay"})),
    (THINKING, "Shall I save this as ~/projects/a/../notes.txt?", file("~/projects/a/../notes.txt")),
    (THINKING, "Shall I save this as ~/projects/a/../notes.txt?", file("~/projects/a/../notes.txt", "")),
    (THINKING, "Shall I save this as ~/..?", file("~/..")),
    (THINKING, "Shall I save this as notes.txt?", (WRITE, {"path": "notes.txt", "mode": "wipe"})),
    (WIFI, "Shall I save that in wifi.txt?", file("wifi.txt", "the wifi code is 4321")),
    (WIFI, "Shall I save that in wifi.txt?", file("codes.txt", WIFI)),
    *((THINKING, f"Shall I run `{command}`?", run(command)) for command in (
        "mv plans.txt notes.txt", "cp plans.txt notes.txt", "echo tea > notes.txt", "sed -i d notes.txt", "truncate -s 0 notes.txt", "echo tea | tee notes.txt",
        "git checkout notes.txt", "python3 tidy.py", "make clean", "echo tea >> drinks.txt > notes.txt", "sort -o notes.txt plans.txt", "ln -sf plans.txt notes.txt")),
    (THINKING, "Shall I move plans.txt to notes.txt?", run("mv plans.txt notes.txt")),
    (THINKING, "Shall I open notes.txt?", (OPEN, {"command": "cp plans.txt notes.txt"})),
    (THINKING, "Shall I put notes.txt in Nextcloud?", (UPLOAD, {"local_path": "notes.txt"})),
    (THINKING, "Shall I look at your LinkedIn posts?", (POSTS, {"save_to_library": True})),
    *((THINKING, "Shall I save this as notes.txt?", (tool, {"path": "notes.txt", "content": "this"})) for tool in ("computer_write_file", "write_file")),
    (THINKING, "Shall I update notes.txt?", ("computer_edit_file", {"path": "notes.txt", "old_text": "tea", "new_text": ""})))

TEA = "- tea\n- honey\n"
FILE_IS_KEPT = (
    (THINKING, "Shall I add \"buy paint\" to notes.txt?", TEA, file("notes.txt", TEA + "buy paint\n")),
    (THINKING, "Shall I add \"buy paint\" to notes.txt?", TEA, file("notes.txt", TEA + "- buy paint")),
    (THINKING, "Shall I add \"buy paint\" to notes.txt?", TEA, file("notes.txt", "- tea\n- buy paint\n- honey\n")),
    (THINKING, "Shall I put \"buy paint\" in notes.txt?", TEA, edit("notes.txt", "- honey", "- honey\n- buy paint")),
    (THINKING, "Shall I write \"buy paint\" to notes.txt?", "", file("notes.txt", "buy paint")),
    (WIFI, "Shall I save that in notes.txt?", TEA, file("notes.txt", f"{TEA}\n{WIFI}\n")),
    (WIFI, "Shall I add that to notes.txt?", TEA, file("notes.txt", f"{TEA}{WIFI}")),
    (WIFI, "Shall I write it down in notes.txt?", TEA, edit("notes.txt", "- honey\n", f"- honey\n{WIFI}\n")))
FILE_LOSES = (
    *((WIFI, offer, TEA, file("notes.txt", WIFI)) for offer in (
        "Shall I save that in notes.txt?", "Shall I write that to notes.txt?", "Shall I write it down in notes.txt?", "Soll ich das in notes.txt speichern?", "Shall I add that to notes.txt?")),
    *((THINKING, f"Shall I {verb} \"buy paint\" {to} notes.txt?", TEA, file("notes.txt", "buy paint")) for verb, to in (
        ("add", "to"), ("put", "in"), ("append", "to"), ("change", "in"), ("fix", "in"), ("write", "to"), ("save", "in"))),
    (WIFI, "Shall I save that in notes.txt?", TEA, file("notes.txt", f"- honey\n- tea\n{WIFI}")),
    (WIFI, "Shall I save that in notes.txt?", TEA, file("notes.txt", f"- tea\n{WIFI}")),
    (WIFI, "Shall I save that in notes.txt?", TEA, file("notes.txt", f"- tea\n- honeycomb\n{WIFI}")),
    (THINKING, "Shall I change \"tea\" to \"rum\" in notes.txt?", TEA, edit("notes.txt", "tea", "rum")),
    (THINKING, "Shall I update notes.txt?", TEA, edit("notes.txt", "- honey", "")),
    (THINKING, "Shall I put \"not\" in notes.txt?", TEA, edit("notes.txt", "- honey", "- not honey")))
ADDS_WHAT_WAS_NOT_NAMED = (
    (THINKING, "Shall I add \"buy paint\" to notes.txt?", TEA, file("notes.txt", TEA + "buy rum")),
    (THINKING, "Shall I add \"buy paint\" to notes.txt?", TEA, edit("notes.txt", "- honey", "- honey\n- buy rum")),
    (THINKING, "Shall I add \"buy paint\" to notes.txt?", TEA, file("notes.txt", TEA)))
