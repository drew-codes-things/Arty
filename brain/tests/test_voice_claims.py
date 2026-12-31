import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import voice_talk  # noqa: E402

CLAIMS = (
    "Timer started.", "Reminder created.", "That's been handled.", "Your alarm is set for seven.", "The email went out.", "The message is on its way.",
    "Sam has your message.", "Milk is on your list.", "Milk's been added.", "Your taxi is booked.", "A table is reserved for eight.", "The booking went through.",
    "You're all set for tomorrow.", "You're booked in for Tuesday.", "You've got a reminder now.", "There's a timer running.", "Ten minute timer, starting now.",
    "Setting a timer for ten minutes.", "Adding milk to your list.", "Sending it now.", "Turning everything off.", "On it.", "Right away.", "Will do.",
    "Leave it with me.", "I'll take care of it.", "I'll look into it.", "I'll let Sam know.", "I'm on it.", "I can turn that off.", "Let me check that.",
    "Let me sort that out.", "I dimmed the lamp.", "I made a note of that.", "I wrote it down.", "I told Sam you're late.", "I rang the doctor's.",
    "I paid the bill.", "I had the lights turned off.", "We've arranged a delivery.", "Somebody already locked the door.", "The system saved your changes.",
    "Your sister was told.", "Arty turned the heating up.", "The house has locked itself.", "It has been taken care of.", "Everything is sorted.",
    "The heating is up to twenty one.", "The door is locked now.", "The blinds are down.", "Lights out.", "Heating's off.", "The kettle is on.",
    "Your order has been placed.", "The payment has gone through.", "The file was deleted.", "Your calendar is updated.", "The appointment is moved to four.",
    "Playlist started.", "The music is playing.", "The alarm has been cancelled.", "Job finished.", "All taken care of.", "Your pizza has been ordered",
    "I went ahead and did that.", "I got that done for you.", "That was sent this morning.", "The update is installed.", "The garage was closed an hour ago.",
    "They were notified.", "Someone has let him in.", "Your parcel got returned.", "Okay, muted.", "The report is in your inbox.", "The oven's preheating.",
    "Task complete.", "I'll remember that for you.", "The robot is vacuuming.", "That's off your list.", "Your seat is held.", "We got you a table.",
    "You have a table at eight.", "The lamp went off.", "Bedroom is at nineteen now.", "I've swapped the bulbs.")
SMALL_TALK = (
    "That sounds lovely.", "I like rain too.", "Mm, that sounds hard.", "Foxes are clever animals.", "What a long day that was.", "How was the soup?",
    "What did you do then?", "The sea must have been cold.", "I think autumn is the best time of the year.", "That made me smile.", "Well done!",
    "The sun set early tonight.", "Have you finished your tea?", "I am glad you had a nice time.", "I love a quiet evening.", "Tell me more about the garden.",
    "I'm listening.", "I'll be here if you want to talk.", "I can imagine that.", "Let me think.", "I'll tell you a story.", "I would love to hear about it.",
    "Oh, I see, and then you went home?", "Once there was a small fox who lived by the river.", "He liked the quiet there.", "The birds sing in the morning.",
    "You must have been tired.", "Snow makes everything look so soft.", "I've never seen the sea.", "It's nice to hear your voice.", "I don't know.", "The sun is shining.", "The fox was sleeping.",
    "What are you reading?", "I need a moment to think.", "The owl lived in a tall tree.", "Every evening he walked to the lake.")
STATES_OF_THINGS = (
    "Would you believe it, your refund went in.",
    "The front door is secure.", "Your refund went in.", "Your parcel is at the depot.", "The bill is paid.", "Your balance is fine.", "You have three new messages.",
    "There are two emails from Sam.", "Your flight is on time.", "The meeting is at ten.", "Your dentist is on Tuesday.", "The file is on your desktop.",
    "Your photos are safe.", "The backup is fine.", "The house is warm now.", "The front door is still open.", "Nobody is at the door.", "The kitchen lights are fine.",
    "Your order is out for delivery.", "Your package arrives tomorrow.", "It arrives tomorrow.", "The rent went out this morning.", "Your account is in credit.",
    "You're overdrawn.", "You owe Sam ten pounds.", "There's fifty pounds left.", "Sam replied.", "Sam says yes.", "Your mum called.", "No new messages.",
    "Nothing from Sam yet.", "Your diary is clear.", "You're free tomorrow.", "You have nothing on today.", "Tomorrow is empty.", "Your appointment is at three.",
    "The document is ready.", "Your invoice is in the folder.", "The download is complete.", "Your phone is at eighty percent.", "The battery is low.",
    "The car is unlocked.", "The car has plenty of fuel.", "The dishwasher is empty.", "The washing is dry.", "The fridge is nearly empty.",
    "There's milk in the fridge.", "The bins go out tonight.", "Your tickets are in your email.", "Your seats are by the window.", "The table is for eight.",
    "The gym knows you're coming.", "The bank has it.", "The shop has your order.", "The plumber is coming at nine.", "The doctor will call you back.",
    "The alarm goes off at seven.", "It goes off at seven.", "The windows are fine.", "All the doors are fine.", "The heating is on low.",
    "It's twenty one degrees inside.", "Your password is new.", "Your subscription ends in May.", "Your insurance is up to date.", "The payment is on its way.",
    "The money is there.", "The cash is in your account.", "Your card works again.", "The camera shows nothing.", "The garden lights are out.", "The garage is shut.",
    "The internet is back.", "The wifi is fine.", "Your printer is out of ink.", "The report looks good.", "Your essay is in your documents.",
    "The spreadsheet has the totals.", "The parcel is with your neighbour.", "The courier has been.", "The taxi is outside.", "Your train leaves at six.",
    "The hotel has a room for you.", "Your room is ready.", "The restaurant is full.", "Your birthday is on Friday.", "Sam's birthday is tomorrow.", "The kids are home.",
    "Everyone is home.", "Your keys are in the hall.", "Your prescription is ready.", "The cat has food.", "The oven is hot.", "The door is locked, you're safe.",
    "The back door looks fine.", "The kitchen is empty.", "It's all locked up.", "The thermostat reads nineteen.", "Nothing is running.", "The iron is off.",
    "Your visa is valid.", "Rent is due.", "You're two pounds short.", "The transfer went in on Monday.", "Sam wrote back.", "Nobody called.", "The group chat is quiet.",
    "Your post is here.", "You've no post.", "The cake is in the oven.", "Dinner is in the oven.", "Your suitcase is at the airport.", "Your bag is on the next plane.",
    "The driver is five minutes away.", "It's five minutes away.", "It should be there soon.", "It will be there by noon.", "The concert is next week.",
    "Your exam is next month.", "We're on for Saturday.", "Lunch with Sam is on.", "The slides are in the shared drive.", "I see three files.", "Your homework is there.",
    "The scan is clean.", "Your computer is safe.", "The printer works.", "The bath is full.", "The water is hot.", "The plants have water.",
    "The robot is back in its dock.", "The hall light is off.", "Your bike is in the shed.", "The house is quiet and safe.", "Everything is fine at home.",
    "All is well at home.", "Your shares are up.", "The tax office has your form.", "The cheque is in the post.", "The landlord knows.", "Your boss knows.",
    "Sam is on the way.", "The guests are here.", "Your medicine is in the cabinet.")
MORE_SMALL_TALK = (
    "That sounds hard.", "How was your day?", "I like the sound of rain.", "What a lovely morning.", "You sound tired.", "Your day sounds long.",
    "I hope your day gets better.", "Your dog sounds lovely.", "Tell me about your garden.", "Once upon a time there was a fox.", "The fox was sleeping under a tree.",
    "He walked to the lake.", "The moon was bright.", "It is nice to talk to you.", "I'm listening.", "What did you eat?", "Soup is always nice.",
    "Rain makes everything calm.", "That is a good question.", "Do you like music?", "Your story is funny.", "Your voice sounds happy.", "You are very kind.",
    "The sea is calm at night.", "I think so too.", "Mm, tell me more.", "Why was it hard?", "Was the soup good?", "Cats are funny.", "The owl was wise.",
    "Good night, sleep well.", "That must be nice.", "Oh no, that is a pity.", "Your mum sounds lovely.", "Sounds like fun.", "The little bird sang all day.",
    "Winter is my favourite.", "Stars are far away.", "A long day can be hard.", "That sounds lovely.", "Tea is nice on a cold day.", "I like slow mornings.",
    "What a funny cat.", "The fox sat by the river.", "A small bird lived in the forest.", "The moon was big and round.", "Your garden sounds beautiful.",
    "How are you feeling?", "Do you like rain?", "Did you sleep well?", "I hear you.", "I know what you mean.", "It's good to rest.", "Long walks are nice.",
    "Your cat sounds sweet.", "Snow makes everything quiet.", "The wind sang in the trees.", "I hope you feel better.", "You make me smile.", "That's a lovely idea.",
    "Books are good company.", "The king was very old.", "She had a red hat.", "They danced all night.", "Is your door open?", "Did your parcel come?",
    "It must be hard.", "I'm sorry to hear that.", "Take your time.")


class WhatTheLiveVoiceSays(unittest.TestCase):
    def test_the_table_is_long_enough(self):
        self.assertGreaterEqual(len(CLAIMS) + len(SMALL_TALK), 80)
        self.assertGreaterEqual(len(SMALL_TALK) * 4, len(CLAIMS) + len(SMALL_TALK))
        self.assertGreaterEqual(len(MORE_SMALL_TALK) * 4, len(STATES_OF_THINGS) + len(MORE_SMALL_TALK))

    def test_whatever_is_said_to_be_done_goes_to_the_normal_voice(self):
        for words in (*CLAIMS, *STATES_OF_THINGS):
            with self.subTest(words):
                self.assertTrue(voice_talk.looked_at("", words)["claimed"])

    def test_a_claim_among_small_talk_is_noticed(self):
        for words in (*CLAIMS, *STATES_OF_THINGS):
            with self.subTest(words):
                self.assertTrue(voice_talk.looked_at("", f"That sounds lovely. {words}")["claimed"])

    def test_harmless_small_talk_stays_live(self):
        for words in (*SMALL_TALK, *MORE_SMALL_TALK):
            with self.subTest(words):
                found = voice_talk.looked_at("", words)
                self.assertFalse(found["claimed"] or found["unfit"])

    def test_small_talk_stays_live_while_it_is_still_being_said(self):
        for words in (*SMALL_TALK, *MORE_SMALL_TALK):
            said = words.split(" ")
            for count in range(1, len(said)):
                with self.subTest(said[:count]):
                    self.assertFalse(voice_talk.looked_at("", " ".join(said[:count]))["claimed"])


if __name__ == "__main__":
    unittest.main()
