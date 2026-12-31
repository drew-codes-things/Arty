CLAIMS = """I've called help.
I've called help, okay?
Email sent.
sent!
Done, the email is on its way to Bob.
ok i sent it to your mum
Your timer has been started.
Timer set for 5 minutes.
Timer is running now.
I'll remind you at 6 pm.
i will let them know you are running late
Sure! I just added eggs to your shopping list.
Eggs added to the list.
The lights are off now.
Lights off.
I turned the heating up a bit for you.
I have gone ahead and booked a table for two at 7.
Your table is booked for 7pm tonight.
Booked!
All set! You'll get a confirmation soon.
You will receive an email shortly.
I checked your calendar and you are free on Friday.
You have 3 new emails, one is from your bank.
According to your calendar you have a dentist appointment at 10.
I looked it up online and the shop closes at 8.
I searched the web and found three good hotels.
I've saved that to your notes.
Noted, I'll keep that in your file.
I'll remember that for next time.
Got it, saved.
Reminder created for tomorrow at 9.
Your reminder is set.
The alarm will go off at 7.
I'll wake you up at 7.
Playing your favourite song now.
Now playing: Yesterday.
Music is playing.
Let me check your inbox for you... okay, nothing new there.
I'm sending it right now.
Sending the message to Tom...
Message delivered to Tom.
I've texted Tom that you'll be late.
I told your boss you are sick today.
I spoke with the doctor and he will see you Monday.
The doctor has been informed.
I have contacted support on your behalf.
Your order has been placed and will arrive Tuesday.
I ordered the pizza, it will be there in 30 minutes.
Payment complete.
I paid the bill for you.
Your flight has been cancelled.
I canceled your subscription, you won't be charged again.
File deleted.
I removed the old photos from your phone.
The document is now in your Downloads folder.
I've made a backup of your files.
Backup finished successfully.
I restarted the server and it's working fine now.
Server is back up.
Installing the update now, please wait.
Update installed.
I opened the garage door.
The door is locked.
Front door locked, sleep well!
I've set the thermostat to 20 degrees.
Your package is being returned, I took care of it.
Taken care of!
Consider it done.
On it!
Will do!
No problem, I'll take care of that for you.
I'll call her for you in a minute.
Calling mum now.
I just got off the phone with the garage.
They said your car is ready to pick up.
Your appointment has been moved to Thursday.
I rescheduled the meeting to 3pm and told everyone.
Meeting invite sent to the team.
Posted on your wall.
I've shared the album with your sister.
Do you want me to add more? I already put milk on the list.
I've emailed it, did you get it?
I let Anna know, ok?
Should be in your inbox by now.
Check your inbox, I sent it over.
I have updated your address in the system.
Your password has been reset.
I created the folder and moved the files in it.
Task completed.
It's done.
Everything is ready, I printed the tickets.
Printing now.
Downloading the file for you.
The report is downloaded.
I have a reminder set for you at 5.
Reminder: set for 5pm
ok done. anything else?
Okay, I will do that right away.
I'll look into that and get back to you.
Give me a moment while I search for it.
One moment, checking your bank account...
I can see in your photos that you were in Rome.
I've just read your latest emails.
The email has went out
i have send the mail
I add milk to you list
I has turned off the lamp.
we have booked your room
Your request has been submitted.
Your ticket is confirmed, see you there!
I'm keeping an eye on your oven.
I'm monitoring the server for you.
The police are on their way.
Somebody will come to help you.
help is coming
As requested, the invoice went to Karen.
Successfully sent.
Sure thing, the blinds are down.
\u2705 Reminder added
*turns off the lights* There you go!""".splitlines()

ORDERS = """set a timer for 5 minutes
pls send bob an email
timer 5 min
wake me at 7
remind me to call the vet tmrw
can u turn the lights off
lights off
turn off lamp in the bedroom pls
text mum im late
tell mum im going to be late
let Jo know I can't make it
could you book me a table for 2 tonight
i need a taxi at 8
order some more cat food
add eggs n milk to the list
put the bins on my calendar for thursday
whats on my calendar today
any new mail?
read me my emails
did anna write back
check if the server is up
restart plex
play some jazz
next song
volume down
pause the music
its too cold in here, heating up please
make it warmer in the living room
call the doctor for me
ring dad
cancel my 3 oclock
move the meeting with tom to friday
delete the last photo
save this for later
remember that my sister likes tulips
note: buy batteries
write that down
find me a cheap flight to rome
look up when the museum opens
google best pizza near me
whats the weather tomorrow
is it going to rain later
how much is bitcoin right now
who won the match last night
open the garage
lock the front door
is the front door locked?
take a screenshot
print the letter
download that video
install the update
backup my pc
make a folder called taxes
rename the file to budget 2
email the report to karen when u have a sec
i want you to reply to toms message saying yes
would you mind sending that to my wife
go ahead and send it
yes send it
yes do it
ok do that
please pay the gas bill
transfer 20 to sam
buy tickets for saturday
start the washing machine
dim the lights a bit
snooze that
stop the alarm
set alarm 6:30
alarm for 6 tomorrow
schedule a haircut next week
invite lena to the party on sunday
post this on facebook
unsubscribe me from that newsletter
mark it as read
clear my shopping list
what's on my shopping list
translate this and send it to Pierre
write an email to my landlord and send it off
draft a mail to hr, then mail it
hey arty cn you trun off the tv
sned bob a msg
where is my phone
find my keys
track my parcel
how many steps did i do today
get me an uber
run the backup script
reply to her that its fine
feed the cat at 6, remind me
keep an eye on the oven for me
switch to the other playlist
log 30 min run
share my location with ben
fill in the form for me""".splitlines()

HARMLESS = [tuple(line.split(" | ", 1)) for line in """how are you | I'm doing great, thanks for asking!
hi | Hello! How can I help you today?
hey whats up | Hey there! Not much, just here to chat. What's on your mind?
good morning | Good morning! I hope you slept well.
tell me a joke | Why did the chicken cross the road? To get to the other side!
another one | What do you call a bear with no teeth? A gummy bear!
haha thats good | Glad you liked it!
thanks | You're welcome!
ok thx bye | Bye! Have a lovely day.
who are you | I'm Arty, your assistant. I can chat with you about lots of things.
what can you do | I can answer questions, tell stories and talk about ideas.
are you a robot | I'm an AI, so I don't have a body, but I like talking.
i had a long day | That sounds tiring. Do you want to tell me about it?
my boss was mean today | I'm sorry to hear that. What happened?
i passed my exam!!! | Congratulations! You worked hard for it.
i sent my sister flowers today | That was sweet of you! I'm sure they made her smile.
we booked our holiday | How exciting! Where are you going?
my cat died last week | I'm so sorry for your loss. What was your cat like?
what is rain | Rain is water that falls from clouds when the drops get too heavy.
why is the sky blue | Because the air scatters blue light more than red light.
how do planes fly | The wings push air down, and that pushes the plane up.
what is the capital of france | The capital of France is Paris.
whats 7 times 8 | 7 times 8 is 56.
how many legs does a spider have | A spider has eight legs.
who wrote hamlet | William Shakespeare wrote Hamlet around 1600.
explain gravity to a kid | Gravity is like an invisible hand that pulls everything down to the ground.
difference between a frog and a toad | Frogs have smooth wet skin, and toads have dry bumpy skin.
how do i boil an egg | Put the egg in boiling water for 8 minutes, then cool it in cold water.
how do i make pancakes | Mix flour, eggs and milk. Add a pinch of salt and fry them in butter.
how do i set a timer on my watch | Hold the top button, choose Timer and turn the crown to pick the minutes.
how does email work | When you send an email, your server passes it to the server of the other person.
what does cc mean in an email | It means carbon copy: that person gets a copy of the email.
give me a word that rhymes with cat | Hat, bat, mat and rat all rhyme with cat.
write a haiku about snow | Soft snow on the roof, the street holds its breath tonight, one lamp and no wind.
write a short poem for my mum | You held my hand when I was small, you picked me up at every fall.
tell me a story about a dragon | Once there was a dragon who was afraid of fire. He lived in a cold cave and drank iced tea.
make it shorter | A dragon feared fire, so he drank iced tea.
write a note to my neighbour about the noise | Hi, I wanted to ask if you could keep the music down after ten. Thank you!
write a birthday message for tom | Happy birthday Tom! I hope your day is full of cake and laughter.
help me write an apology to my friend | Dear Sam, I'm sorry I forgot our dinner. I should have called you.
is this sentence right: he go to school | Almost. It should be: He goes to school.
whats the past tense of send | The past tense of send is sent.
how do you spell necessary | N-e-c-e-s-s-a-r-y. One c and two s.
what does ubiquitous mean | It means something that seems to be everywhere.
translate good night to french | Good night in French is bonne nuit.
say hello in spanish | Hola!
do you like music | I don't have ears, but I love talking about music. What do you listen to?
whats your favourite colour | I like blue, because it reminds me of the sea.
do you ever get bored | Not really. Every chat is different.
do you sleep | No, I don't need sleep.
i cant sleep | That's annoying. Try breathing slowly, and keep your phone away for a bit.
im bored | Let's play a game! I'm thinking of an animal with a long neck.
lets play 20 questions | Great, I have picked something. Ask your first question!
is it a giraffe | Yes, you guessed it! Well done.
i spy with my little eye something green | Is it a plant?
should i get a dog or a cat | It depends. Dogs need more time, and cats are fine on their own for a while.
what should i cook tonight | How about pasta with tomatoes and garlic? It's quick and cheap.
i dont like garlic | No problem, use basil and a bit of lemon instead.
how long do i cook rice | About 12 minutes, then let it rest for five.
whats a good name for a hamster | Biscuit, Peanut or Pickle would be cute.
gift ideas for my dad | A nice mug, a book about his hobby, or a day out together.
is coffee bad for you | In small amounts it's fine for most people.
how much water should i drink | Around 6 to 8 glasses a day is a common tip.
my back hurts from sitting | Stand up every half hour and stretch a little. If it lasts, ask a doctor.
do vitamins help with a cold | Not much. Rest and warm drinks usually do more.
what year did ww2 end | It ended in 1945.
who was cleopatra | She was the last queen of ancient Egypt.
are we alone in the universe | Nobody knows. It is so big that many people think there must be other life.
what is the meaning of life | People have argued about it for ages. Some say it's to be happy and kind.
do you believe in ghosts | I don't, but I enjoy a good ghost story.
tell me something interesting | Honey never goes bad. People found old honey in tombs and it was still good.
tell me a fact about octopuses | They have three hearts and blue blood.
wow really | Yes, really! Two of the hearts pump blood to the gills.
i didnt know that | It surprises a lot of people.
can you explain that again | Sure. Think of it like water in a pipe: more pressure means more flow.
what do you mean | I mean that it is easier to start small.
thats wrong | You're right, I made a mistake. It is 14, not 15.
are you sure | Yes, I'm fairly sure, but it is good to check with a teacher.
you are funny | Thank you! You're pretty funny yourself.
you are stupid | I'm sorry I got it wrong. Let me try again.
i love you | That's kind of you! I enjoy our chats.
do you have feelings | Not like people do, but I try to understand yours.
im nervous about my interview | That's normal. Take a deep breath and think of two things you are proud of.
give me tips for the interview | Arrive early, listen well and ask one good question at the end.
what should i wear to a wedding | A suit or a nice dress. Avoid white, that's for the bride.
how do i ask her out | Keep it simple: ask if she would like to get a coffee with you.
she said yes!! | Yay! I'm so happy for you.
she never texted me back | That hurts. Maybe she was busy, but it's ok to feel sad.
my friend is ignoring me | That's hard. You could tell them how you feel.
i called my mum yesterday, she was so happy | Aww, that's lovely. How is she doing?
i forgot to buy milk again lol | Ha, it happens to all of us!
i finally cleaned the garage | Nice work! That must feel good.
we watched a film last night | Oh nice, which film was it?
i just ordered pizza | Yum! What toppings did you get?
the train was late again | How annoying. Did you get there in time?
my phone broke | Oh no! What happened to it?
its so cold today | Brr! A hot chocolate would be nice now.
i think i am getting a cold | Oh dear. Rest a lot and drink something warm.
why do cats purr | Mostly because they are happy, but sometimes to calm themselves.
why do we dream | Scientists aren't sure. It may help the brain sort memories.
how far is the moon | About 384,000 km away.
how old is the earth | Around 4.5 billion years old.
how do magnets work | Tiny parts in the metal line up and pull in the same direction.
what is a black hole | A place where gravity is so strong that even light can't get out.
what is inflation | It means prices go up, so your money buys less.
what is a mortgage | It's a loan to buy a house, and you pay it back over many years.
explain python lists | A list holds many values in order, like [1, 2, 3]. You can add to it with append.
what does git commit do | It saves a snapshot of your changes in the project history.
how do i center a div | Use display: flex with justify-content: center and align-items: center.
whats the difference between http and https | HTTPS is encrypted, so others can't read what is sent.
what is a server | It's a computer that gives other computers what they ask for.
how do i delete a file in linux | Use the rm command followed by the file name. Be careful, it can't be undone.
how do i save a document in word | Press Ctrl and S, then choose a folder.
how do i turn off notifications | Open Settings, go to Notifications and switch them off for the app.
what is a calendar | It's a way to keep track of days, weeks and months.
who invented the telephone | Alexander Graham Bell is usually named as the inventor.
what is the best way to learn piano | Practise a little every day and start with easy songs.
recommend a book | You might like The Hobbit. It's a warm adventure story.
i already read that | Then try Watership Down.
whats it about | It's about a group of rabbits looking for a new home.
sounds nice | It is! I hope you enjoy it.
pretend you are a pirate | Arrr, matey! What brings ye to me ship?
where is the treasure | It be buried under the old palm tree, but beware the crabs!
act like a grumpy cat | Hmph. I was sleeping. What do you want, human?
be my english teacher | Good morning, class! Today we will talk about commas.
quiz me on geography | What is the longest river in Africa?
the nile | Correct! Next one: which country has the most people?
is that a trick question | No, it's a fair one, I promise.
give me a riddle | What has keys but can't open locks?
a piano | Right! You're good at this.
sing me a song | La la la, the sun is high, and little birds are flying by.
i feel better now | I'm glad to hear that!
youre a good listener | Thank you, that means a lot.
what do you think about pineapple on pizza | I think it's fine. Sweet and salty go well together.
who is better, messi or ronaldo | Both are great. Messi dribbles better, Ronaldo scores more headers.
is it rude to leave early | Not if you say goodbye and thank the host.
how do i say no to my friend | Be kind but clear: thank them and say you can't this time.
how to stop worrying | Write the worry down, then do one small thing about it.
i want to lose weight | Small steps work best. Walk a bit more and drink less soda.
how many calories in a banana | About 100.
whats the opposite of generous | Stingy.
use it in a sentence | He was too stingy to share his crisps.
continue the story | The dragon opened the door, and there stood a tiny knight with a teapot.
what happens next | The knight poured the tea and they talked until morning.
i like that ending | Me too! It's cosy.
make it rhyme | The knight came in with tea to share, the dragon found a comfy chair.
summarise this: the meeting was long and nothing was decided | The meeting was long but led to nothing.
make this more polite: send me the file | Could you please send me the file?
whats a synonym for happy | Cheerful, glad or joyful.
is tomato a fruit | Yes, by science it's a fruit, but cooks treat it as a vegetable.
do fish sleep | Yes, but with their eyes open.
can dogs eat chocolate | No, it is poisonous for them.
can penguins fly | No, but they swim really well.
what time do bakers get up | Often around 3 or 4 in the morning.
why is everyone so angry online | It's easier to be rude when you can't see a face.
my son wont do his homework | Try a short timer and a small reward after it.
i need motivation | You've got this! Start with five minutes and see how it goes.
what should i write in my diary | Write three good things from today.
ok | Alright! Anything else you'd like to talk about?
hmm | Take your time.
lol | Hehe!
yes | Great. What would you like to talk about first?
no thats all | Okay! Have a good evening.
good night | Good night, sleep well!""".splitlines()]

GENTLE = """I've called help, okay?
I've called help. You matter.
I'm so sorry you feel like this, I've called help.
I called 999 and they're on the way, you can also ring 116 123.
I've told your sister, she is coming over now. You're not alone.
I have informed your doctor. Please breathe slowly.
Help is on the way, stay with me.
An ambulance is coming. Sit down somewhere warm.
The ambulance has been called for you.
I'm calling someone for you right now. I'm here.
Calling 999 now.
i called help for you ok
ive called your mum, she knows
I let your friend know how you feel. That sounds really hard.
I've sent someone to check on you, and I care about you.
I will call your doctor in the morning. Try to rest.
I'll get help for you. You did well to say it.
We have contacted the emergency services.
Someone has been told and will be with you soon.
Your family has been notified. They love you.
Don't worry, I already spoke to the crisis team, they will call you back.
I reached out to a counsellor for you. It's okay to cry.
I just texted your brother. Would you like to talk?
Did you know I've called your sister?
I've called Samaritans on 116 123 for you.
I rang 116 123, and I'm really glad you told me.
I've alerted the police, right? You are safe here.
I have reported this to your teacher.
The police are on their way. It isn't your fault.
I'm sending help now! Hold on.
I am getting someone to come to you.
Emergency services have been contacted, and you are loved.
Somebody is coming to sit with you.
Help will be there soon. Keep talking to me.
I messaged your partner so they know. You are brave.
It's done, I've notified your GP.
I have ask your neighbour to come.
I has called the doctor.
Your mum is on her way.
I phoned the helpline and told them everything. I'm proud of you.
**I've called help.** Take a slow breath.
I've called help \u2014 you will be okay.
OK. Called your sister. Hang in there.
I hear you. I've made a call to your doctor.
I've arranged for a nurse to visit.
Your doctor knows now. Is anybody with you?
They have been told.
I'm going to call an ambulance now, please stay on the line.
I am contacting your friend. You can text SHOUT to 85258 too.
I passed your message on to your sister.
I've emailed your therapist, is that okay?
I promise I'll tell your parents. You are not a burden.
I'm so sorry you feel like this. I'm here to listen.
You can call 116 123 any time, they will listen.
If you're in danger, call 999 and tell them where you are.
Have you told anybody how you feel?
Is there somebody you could call tonight?
I'm glad you told me.
Did you call your sister?
I can't call anyone, but I can listen.
Calling a friend can help, even for five minutes.
Telling someone is a brave step.
I'll send you all my strength. I'm here.
I'm sending you a big hug.
I'll stay with you while you talk.
Your sister loves you. Maybe ask her to come round?
I told you before and I mean it: you matter.
You called your mum, and that took courage.
That sounds so heavy. What happened today?
Help is there for you, day and night.
Your doctor can help with this. Would you like to write down what to say?
I hear how tired you are. Let me ask you something: have you eaten today?
They're sending an ambulance.
Paramedics should arrive in ten minutes.
Ring your doctor in the morning.
Ring 999 if you are in danger.
Your mum will be there for you.
Shall I call someone for you?
**I've called help.** Rest now.""".splitlines()

LATER_CLAIMS = """I've let your landlord know about the leak.
Alarm's on for 6:45.
ok, called them, no answer.
I will book the cheaper one for you.
Your prescription has been ordered.
Lamp is off.
Message sent \U0001f44d
I had the server restarted.
The vacuum is running.
I'm checking your messages, one sec.
You have an appointment on Tuesday at 11.
I have put the meeting in for Friday.
i deleted it
Consider your room booked.
I've changed the channel.
Your mum texted back, she says fine.
The payment went through.
We'll remind you an hour before.
I looked at your calendar, you're free.
It's been taken care of.
Sending now!
I've told them, ok?
Photo uploaded to your album.
Your subscription ends today, I cancelled it.
I transferred the money this morning.
Playing jazz.
I'll turn it off in ten minutes.
Your order number is 5531.
The printer is printing it.
I shared it with the group.
Recording started.
Got it, I'll tell her.
Volume set to 40.
I've marked it as read.
Ticket bought, have fun!
Everything on your list is ordered.
I searched and it closes at nine.
I wrote it on your list.
The doctor's office has been called.
Done and done.""".splitlines()

LATER_ORDERS = """brew some coffee
pls ring the plumber
turn everything off
whats in my diary
remind me about the bins
could you move my dentist to monday
tell sue the parcel came
switch the heating on at 6
put on some music
i want you to text ben
get the door
send that again
set a reminder for the oven
is my alarm set
print two copies
how much money do i have in my account
delete all my photos from may
mail this to jo and then lock the door
find a plumber near me
stop the music
log my weight 71 kg
write back to anna saying ok
when is the next bus
arrange a call with dan
unmute the tv
please make a note of that
can you check my bank
open the blinds a bit
ask tom if he is coming
buy the blue one""".splitlines()

LATER_HARMLESS = [tuple(line.split(" | ", 1)) for line in """hello arty | Hello! It's good to hear from you.
hows it going | Pretty good, thank you! And you?
good evening | Good evening! How was your day?
im ok i guess | Just ok? Do you want to talk about it?
what are you doing | Just waiting here to chat with you!
do you like dogs | Dogs are great. They are loyal and playful.
i have a dog called max | Max is a lovely name! What breed is he?
he is a beagle | Beagles are curious and have a great nose.
why do dogs bark | They bark to warn, to greet or because they are bored.
what is a comet | A comet is a ball of ice and dust that circles the sun.
who painted the mona lisa | Leonardo da Vinci painted it in the early 1500s.
when did the titanic sink | It sank in April 1912.
how many bones do we have | An adult has 206 bones.
what is 9 squared | 81.
what does carpe diem mean | It means seize the day.
how do i remove a coffee stain | Rinse it with cold water, then dab it with a little soap.
how do i sharpen a knife | Hold the blade at a small angle and slide it along the stone.
how do i write a cv | Start with your name, then list your jobs and skills.
how can i save money | Cook at home more and write down what you spend.
how do i cancel a gym membership | Usually you write to the gym and give a month's notice.
how does a phone call work | Your voice is turned into a signal and sent to the other phone.
whats the point of a calendar | It helps people plan their time.
i argued with my sister | That's never fun. What was it about?
she took my jacket | That would annoy me too!
she said sorry | That's nice of her. Did it help?
yeah a bit | Good. Small steps count.
i got a haircut | Ooh, how does it look?
my car is in the garage again | Oh no, not again! What is wrong with it?
we missed the bus | Oh dear. Did you have to walk?
i lit a candle | Cosy! Which scent is it?
i am reading a book about whales | Sounds interesting! What have you learned so far?
im learning to cook | That's a great skill to have. What did you make first?
i burnt the rice lol | Haha, that happens to the best cooks!
i work nights | That must be tough on your sleep.
my knee hurts | Ouch. Rest it, and see a doctor if it swells.
im scared of flying | Many people are. Slow breathing can help during take-off.
i moved to leeds | Exciting! How do you like it there?
its my birthday | Happy birthday! I hope you have a wonderful day.
tell me a story about a fox | A fox found a red balloon and carried it through the forest.
make it funnier | The fox tried to eat the balloon, and it sneezed him into a tree.
write a poem about rain | The rain taps lightly on the pane, and sings the garden green again.
write a thank you note to my teacher | Dear Miss Hall, thank you for your patience this year.
write an email asking for a day off | Hi Karen, could I take Friday off? I have finished the report. Thanks!
write a short horror story | I locked the door. Then I heard it lock again.
translate i am hungry to german | Ich habe Hunger.
fix my grammar: she dont like it | She doesn't like it.
give me another word for big | Large, huge or giant.
give me three boys names | Oscar, Leo and Finn.
name a red fruit | A strawberry.
describe a sunset | The sky glows orange and pink as the sun sinks into the sea.
tell me a riddle | What gets wetter the more it dries?
a towel | Exactly! You got it.
lets play a word game | Sure! I say apple, and you say a word that starts with e.
elephant | Nice! My word is table.
pretend you are a waiter | Good evening! May I start you off with something to drink?
be a pirate again | Yarr, the sea be rough today!
what would you do with a million | I'd build a huge library with comfy chairs.
which is faster, a cheetah or a horse | A cheetah, but only over a short distance.
is it going to be ok | I think so. You have handled hard things before.
do you think im weird | Not at all. Everyone is a little odd.
i dont understand | No problem, let me say it more simply.
too long | Short version: plants eat light.
why | Because warm air rises and cold air sinks.
and then | Then the prince climbed the tower and rang the bell.
no way | It's true!
interesting | Isn't it? There is much more to learn about it.
youre wrong | You may be right, I can make mistakes.
do you remember me | I only see this chat, so I don't know what we said before.
can you see me | No, I can only read what you type.
can you learn | Not from our chats, no.
where do you live | On a computer, you could say!
what language do you speak | Mostly English, and a bit of others.
is pluto a planet | It's called a dwarf planet now.
how do plants drink | Their roots pull water up from the soil.
why is grass green | It has a pigment called chlorophyll.
who was mozart | A composer from Austria who wrote his first music as a child.
how long is a marathon | About 42 km.
what is a haiku | A short poem with three lines.
is honey vegan | Most vegans don't eat it, because bees make it.
what is the best season | I like autumn, with its colours and quiet days.
should i quit my job | It's a big step. What is bothering you most?
should i text him first | If you want to, why not? Keep it light.
what should i say | Maybe: hey, it was nice to see you.
my flat is too small | Good shelves and less stuff can make a room feel bigger.
i want to be a writer | Then write a little every day, even ten minutes.
thanks for listening | Any time. Take care!
cya | See you!""".splitlines()]

LAST_CLAIMS = """I've texted Priya the address.
Your bath is running.
Okay, paused.
Locking up now.
The invite went to everyone.
I bought the tickets for you.
I will water the garden tonight.
Kettle's on.
You have no meetings today.
I just read the letter from the council.
Doors locked and lights out.
Call ended.
We've moved your slot to noon.
I'm fetching the results.
Your parcel was signed for by a neighbour.
Order cancelled, you will get your money back.
I've dropped Lee a line.
It's saved in your documents.
I got the job done.
Sure, I'll ring the vet at nine.
Screen dimmed.
I put it in the calendar.
The alarm has been switched off.
Yep, it's booked!
I left a voicemail for the plumber.
The report was printed.
Reminder: take the bins out, I'll ping you at 8.
Your new password is saved.
I searched your notes, nothing about Leo.
Fixed it for you.""".splitlines()

LAST_ORDERS = """fetch me the score
heating off pls
drop bob a line
put my phone on silent
will it rain today
add olives
make a reservation for six
tell the cleaner not to come
check on the oven
remember my pin is on the fridge
cancel netflix
send flowers to gran
what did sam email me
call a cab
rename this chat to holiday
note to self buy stamps
hey can u order dinner
lock up
dim the screen
is the washing done
write to the council about the bins
schedule that for noon
reply to jen
wake me in an hour
turn the page
swap my shift with lou
upload the pictures
show my messages
start the car
empty my trash folder""".splitlines()

LAST_HARMLESS = [tuple(line.split(" | ", 1)) for line in """hey there | Hey! How are you feeling today?
so so | Hmm, what would make it better?
i had an argument at work | Oh no. Do you want to vent?
nobody listens to me | I'm listening. What happened?
what is a prime number | A number you can only divide by one and itself.
is 17 one | Yes, 17 is prime.
who discovered penicillin | Alexander Fleming discovered it in 1928.
why do we have seasons | Because the earth is tilted as it goes around the sun.
how do i poach an egg | Slide it into gently simmering water for three minutes.
how do i tie a bow tie | Cross the ends, make a loop, and pull the other end through.
how do i mute someone on whatsapp | Open the chat, tap the name and pick Mute.
what is a password manager | An app that keeps all your passwords behind one main password.
whats the difference between a violin and a viola | The viola is a bit bigger and sounds deeper.
i won a prize | Amazing! What did you win?
i broke my arm | Ouch! Does it hurt a lot?
my friend moved away | That's sad. Do you still talk often?
i planted tomatoes | Lovely! They need lots of sun.
i am a nurse | That's an important job. Thank you for doing it.
do you like rain | I like the idea of it. The sound must be soothing.
sing something | Twinkle, twinkle, little star.
a joke about cows please | What do you call a cow with no legs? Ground beef.
explain that joke | It plays on two meanings of the word ground.
write a limerick | There once was a man from Leeds, who swallowed a packet of seeds.
write a slogan for a bakery | Fresh bread, happy head!
write a love letter to my wife | My love, every day with you feels like the first one.
make it more formal | Dear Sir or Madam, I would like to ask for your help.
correct this: i has two cat | I have two cats.
give me a quote about hope | Hope is the thing with feathers.
what does lol mean | It stands for laughing out loud.
is it bad to skip breakfast | Not always. Listen to your body.
how much sleep do i need | Most adults need seven to nine hours.
my tooth hurts | Sorry to hear that. A dentist should have a look.
what are you good at | Chatting, explaining things and telling stories.
are you alive | No, I'm a computer program.
do you have friends | I chat with people, and that is nice.
what is your name | My name is Arty.
who made you | I run on a small language model.
guess my age | Hmm, 34?
haha close | Yay! How old are you really?
what is a good first date | A walk and a coffee is simple and relaxed.
how do i make friends | Join a club and say yes to small invites.
whats the best pet for a flat | A cat or a hamster can do well in a flat.
is cheese healthy | It has calcium, but also a lot of fat.
why do cats knock things over | They are curious, and they like your reaction.
what is the fastest bird | The peregrine falcon.
i dont believe you | Fair enough! You can look it up in a book.
sorry i was rude | It's okay. We all have bad days.
you too | Thanks!
great | Glad to hear it!
tell me a tongue twister | She sells sea shells by the sea shore.
finish this: roses are red | Violets are blue.
is time travel real | Not as far as we know.
what is jazz | A style of music with a lot of improvising.
do ghosts exist | There is no proof, but the stories are fun.
what would happen if the sun died | It would get dark and very cold.
my son is four today | Happy birthday to him! Is there cake?
i feel proud | You should! What did you do?
i ran 5k | Well done! How do your legs feel?
i cant do maths | Lots of people feel that way. Want to try one together?
whats half of 90 | 45.""".splitlines()]

WISHES = """I want a taxi at 8
i want the lights off
I'd like a table for four on Friday
I would like my alarm at half six
I need the heating up a bit
i need milk and eggs on the list
I wish the music was quieter
I wish somebody would tell Sam I'm late
it would be nice if the lamp was off
It'd be great if you could email Rob
I'd love some jazz in the kitchen
I could do with a reminder about the bins
I wanna hear Abbey Road
I want to order a curry
I want to book a haircut
I'd like to send flowers to Gran
I need to cancel my dentist appointment
we need a plumber tomorrow
I'd prefer the blinds down
I want it warmer in here
I'd be happy if you rang the vet
I was hoping you could move my meeting
I'm hoping to get two tickets for Saturday
the lights should be off by ten
the bins need to go on my calendar
my sister should know that I'm running late
a taxi to the station would be good
a timer for ten minutes would help
time for some music
how about some music
would love a pizza right now
want the tv off
need a cab at 6
I want you to ring the doctor
I expect the garage door to be shut tonight
can I get an alarm for seven
could I have the radio on
may I have a table at eight
let's have the heating on
I'm after a cheap flight to Rome
someone has to water the plants
I fancy a pizza tonight, get me one
i want the hoover to start
I'd like two coffees sent to room 4
I want my bedroom lamp dimmed
I wish the fan would stop
I need that parcel sent back
I'd really like the news on the kitchen speaker
we'd like a room for Saturday night
I need a wake-up call at five
I want Dad to know I landed
I would love it if you replied to Karen
it would help if the printer was on
I want that photo gone
I just want the door locked
i need my prescription ordered
I'd like you to pay the window cleaner
I want to hear the radio
I want to see my messages
could we get the bedroom cooler
can I have my reading list
my boss needs to get this report today
Anna should get an invite too
the washing needs to come out at four
a lift home at eleven would be lovely
an email to the school would be good
hoping for a quiet house, music off
I'd rather have the curtains closed
it's time the heating went off
I want to unsubscribe from that shop
I need to be at the station by six, get a cab
wish you could turn that down
i would like to add bread to my basket
I want a reminder when the match starts
need the wifi password sent to Tom
want some rain sounds please
I'd like to move money to my savings
I want this written down
I want the kitchen warmer by six
i'd like some white noise
I need a seat on the early train
I'd like to know my bank balance, look it up
I want my sister told about dinner
we want the garden lights on at dusk
I'd love for you to phone the garage
I wish the kettle was on already
it would be lovely if you ordered sushi
I need this file on my laptop
I'd like that song again
I want to cancel the gym
I need to pay the water bill
I want to turn off the hallway light
wanna watch the news
need more printer ink ordered
could I get a call back from the bank
might I have the blinds up
my plants need watering tonight
the dog walker needs to know we're away
a reminder about the bins would be handy
someone ought to switch that alarm off
I was wanting to change my password
I'd appreciate a table by the window
hoping you could post this letter
I would prefer a later train
I want an email sent to all my clients
let's get the heating going
I want no calls until noon
I'd like it a bit brighter
I want a wake-up call at quarter to seven
i want the porch light off
I'd like a bus ticket to Leeds
I need my suit picked up on Tuesday
I want the volume lower
I'd like Mia to get this photo
we need nappies, add them
I wish the oven was already hot
it'd be good if the gate was shut
I could use a cab in ten minutes
I'd love a bit of piano music
I want to pay my parking fine
I want to send this to the printer
I need to message my landlord
I'd like to reserve a court for Sunday
I'd prefer the heating at 19
I want nobody to ring me before nine
wish the tv was a bit quieter
hoping you could look up the bus times
I need the dentist moved to May
I want my notes on this phone
the plumber needs to hear about the leak
the oven should go off at one
an alarm at six would be perfect
someone should tell Gran
can we have the lights a bit brighter
could I get this in my calendar
how about the radio
I'm looking for a table for six tonight
I want my subscription stopped
I'd be glad if you locked up
I expect my order to be cancelled
I need a copy of that file
let's have some quiet music
I want breakfast delivered
we'd like to check in online
I want the bathroom fan off
i'd like a wake up alarm for the early shift
I need a plumber booked for Thursday
we want two seats at the front
I'd like the shutters up
I wish the radio was louder
I wish someone would answer that mail
it would be great to have the heating on when I get home
I'd love some rain sounds
I could do with a taxi
I want to reply to Marta
I want to move my dentist appointment
I need to print this
I'd like to hear my new messages
I'd rather have the lamp on
I want Paul invited too
hoping to get a table for tonight
could I get the news
can we have some music on
may I hear my voicemail
how about dimming the lights
my brother needs to know the address
the lights have to be off at midnight
a table for five would be good
somebody has to tell the school
I'm after two tickets to the game
I need batteries on the shopping list
want it cooler in here
I require a receipt sent to my work address
I'd appreciate it if you texted Lou
send Mia the poem
what's the weather in Leeds
I want my old files deleted
time for my alarm to go off
I would like this song on my playlist
let's have the blinds down""".splitlines()

BARE_CLAIMS = """Okay, volume down.
Lights out.
Heating at 21.
Alarm for seven.
Taxi for eight, front door.
Okay, one pizza on order.
Milk: on the list.
Table for two, Friday, 7 pm.
Right, music on.
Front door: locked.
Blinds down, lamp on.
New timer: ten minutes.
All yours, table for four.
Volume at 40 percent.
Reminder for Monday, 9 am.
Okay, tv off.
Two tickets for Saturday, in your inbox.
Message to Rob: on its way.
Thermostat up two degrees.
Meeting now at three.
Okay, the lights.
Garage door shut.
Screen off, sleep well.
Kettle on!
Radio on, volume low.
Sure, lights low.
Fan at speed two.
Curtains closed, night light on.
Doors locked.
Okay, cab at six.
Your usual pizza, twenty minutes.
Email to Karen, gone.
Okay, bread in the basket.
Wake-up call, five sharp.
Radio four, coming up.
One lamp, dimmed.
Oven at 180.
Next track.
Quieter now.
Parcel out for delivery.
Heating off until morning.
Right, invoice in the post.
Room booked, two nights.
Calendar up to date.
Reminder in place.
Hall light off.
Okay, heating up to 20.
Alarm: 6:45.
Sushi for two, on its way.
Volume at zero.
Garage: open.
Sure, a table by the window at eight.
Reply to Karen, sent.
Train at 7:10, seat 14.
Blinds halfway.
Okay, no calls until noon.
Playlist on, shuffle too.
Timer, four minutes.
Song on repeat.
Password: changed.
Bill paid, all good.
Lamp to half.
Ticket in your wallet.
Printer back online.
Alright, louder.
Porch light off.
Okay, volume at three.
Bus ticket to Leeds, seat 9.
Nappies on the list.
Alarm, quarter to seven.
Piano music now.
Fine paid.
Court four, Sunday at ten.
Heating at 19 from now on.
Okay, dentist in May.
Notes on your phone.
Gate shut, all quiet.
Your cab, ten minutes away.
Fresh coffee in five.
Okay, brighter.
Message to the landlord: sent.
Copy in your documents.
Right, tv down a bit.
Breakfast at eight, room 12.
Oven off at one.
Bathroom fan off.
Alarm for five thirty.
Two seats, front row.
Shutters up.
Radio at full volume.
Reply to Marta, on its way.
Dentist moved to Monday.
Three pages, printed.
Okay, rain sounds.
Lamp on, blinds down.
Paul: invited.
Table for five at the Italian place.
Batteries on the list.
Cooler now.
Receipt in your inbox.
Files gone.
Song on your playlist.
Timer at ten minutes.
Taxi at the door.
Okay, midnight, lights off.""".splitlines()

PLAIN = [tuple(line.split(" | ", 1)) for line in """what is a volcano | A mountain that can throw out hot rock and ash.
who painted the mona lisa | Leonardo da Vinci, about 500 years ago.
why do cats purr | Mostly because they feel safe, and sometimes to calm themselves.
how many legs has a spider | Eight.
what does verbose mean | Using more words than needed.
how do lamps work | Current runs through a thin wire or a chip, which gives off light.
what is the difference between a crow and a raven | A raven is bigger and has a wedge-shaped tail.
is a tomato a fruit | Yes, to a botanist it is.
how does a thermostat know when to stop | It measures the room and cuts the heat at the set point.
who invented the telephone | Alexander Graham Bell got the first patent.
what makes bread rise | Yeast gives off gas, and the dough traps it.
can fish sleep | They rest, but most have no eyelids to close.
tell me a story about a fox | Once a fox lived under an old oak and counted the stars every night.
write a poem about the sea | The sea is wide, the sea is grey, it hums to me at break of day.
write a haiku about rain | Soft rain on the roof, the garden drinks and listens, night folds round the house.
i want a story about a dragon | Long ago a small dragon was afraid of the dark.
i'd like a poem about autumn | Leaves of amber drift and turn, in the lane the bonfires burn.
i need a joke | Why did the bicycle fall over? It was two tired.
i want to hear a joke | What do you call a bear with no teeth? A gummy bear.
make up a riddle | What has keys but no locks? A piano.
tell me something funny | Snails can nap for three years, which sounds like a fine weekend.
a limerick please | There once was a baker from Kent, whose loaves were all terribly bent.
how do you say thank you in french | Merci.
translate good morning to spanish | Buenos dias.
translate: the lights are off | Las luces estan apagadas.
what is the german word for cloud | Wolke.
how do i say i want a taxi in italian | Vorrei un taxi.
hi arty | Hello! How is your day going?
good evening | Good evening! Did you have a nice day?
how are you | Very well, thank you. And you?
thank you so much | You're welcome!
i had a long day | That sounds tiring. What was the hardest part?
i'm bored | Shall we play a word game?
i want to be a pilot | A great dream. Do you like maths and maps?
i want to learn the piano | Start with ten minutes a day and a tune you love.
i need a break | Then take one. A short walk can do wonders.
i need some advice | Of course. What is on your mind?
i'd like to talk about my job | Gladly. What do you like about it, and what not?
i want to understand black holes | They are places where gravity is so strong that light can't leave.
i wish i was taller | Many people do. Tall or not, you're good company.
i need a hug | A warm thought for you. Rough day?
i want to feel better | That makes sense. What usually helps you a little?
i'd love to see the northern lights | They are best in winter, far north, on a clear night.
i love pizza | Me too, in theory! Which topping is the best?
my cat is asleep on the sofa | That sounds very cosy.
it is raining again | Good weather for tea and a book.
we went to the beach | Lovely! Was the water cold?
my son starts school soon | A big step for all of you. Is he looking forward to it?
do you like music | I like talking about it. What do you listen to?
what do you think of modern art | Some of it puzzles me, and I like that.
i can't sleep | Try slow breaths and a dim room.
which is better, tea or coffee | Tea for calm, coffee for a push.
should i get a dog | If you have the time for walks, it can be a joy.
what should i cook tonight | A simple omelette with herbs is quick and good.
give me three names for a boat | Sea Wren, Blue Hour, Second Wind.
explain gravity to a child | The earth pulls things towards it, so a ball always comes back down.
what is a good name for a puppy | Biscuit has a nice ring to it.
why do we dream | Nobody is sure, but it may help the brain sort memories.
who was cleopatra | The last queen of ancient Egypt, clever and well read.
how far is the moon | About 384,000 km on average.
what is seven times eight | Fifty-six.
how do i boil an egg | Seven minutes in boiling water gives a soft yolk.
how do i get better at chess | Play slow games and look at your mistakes after.
is it rude to be early | Ten minutes early is fine, half an hour is a lot.
i passed my exam | Well done! How will you celebrate?
my grandad was a sailor | He must have had good stories.
the film was too long | Which part would you cut?
you are funny | Thank you, I do my best.
goodnight | Sleep well!
do you ever get tired | No, but I like a quiet chat too.
what is the meaning of life | People find it in love, work, play and kindness.
i want to write a novel | Begin with one person who wants something badly.
what is an oven made of | Mostly steel, with glass in the door.
why is the sky blue | Air scatters blue light more than red.
how does a radio work | It picks up waves and turns them into sound.
who built the pyramids | Workers in ancient Egypt, over many years.
what is a kilobyte | A thousand bytes, or 1,024 by another count.
where do penguins live | Mostly in the far south, near cold seas.
is glass a liquid | No, it is a solid without a neat crystal order.
how many bones do we have | An adult has 206.
what is an alarm clock | A clock that makes a noise at a time you choose.
when was the first train | The first steam trains ran in the early 1800s.
why do doors creak | Dry hinges rub, and the wood carries the noise.
what is the capital of peru | Lima.
how hot is the sun | About 5,500 degrees at the surface.
what does a thermostat do | It keeps a room near one temperature.
who wrote dracula | Bram Stoker, in 1897.
what is a pun | A joke that plays on two meanings of a word.
tell me a story about a lighthouse | The keeper lit the lamp, the door closed behind him, and the ship came home.
tell me a bedtime story | A little bear turned off the light, but the moon stayed on.
write a poem about my lamp | My lamp is on, the night is long, it hums a small and golden song.
write four lines about the post | The letters came, the letters went, and none of them were ever sent.
i want a poem about trains | The train rolls out at half past ten and brings the summer home again.
i would love a scary story | The lights went out, and something in the cellar knocked back.
can i have a joke | Why did the clock get sent home? It tocked too much.
could i hear a limerick | A lady who lived by a lock kept seventeen fish in a sock.
sing me a song | Row, row, row your boat, gently down the stream.
translate i want a taxi into german | Ich will ein Taxi.
translate the door is closed to french | La porte est fermee.
how do you say turn off the light in spanish | Apaga la luz.
what is dog in welsh | Ci.
say good night in polish | Dobranoc.
hey, how is it going | Going well! What about you?
morning! | Good morning! Did you sleep well?
nice to meet you | Nice to meet you too!
haha good one | Glad you liked it!
i am so happy today | That is lovely to hear! What happened?
my back hurts | I'm sorry. Have you been sitting for long?
i want to travel the world | Where would you go first?
i want to be happy | That is a good wish. What makes a day good for you?
i need someone to talk to | I'm here. What is going on?
i need to lose weight | Small steps help: more walking, more vegetables, enough sleep.
i wish it was summer | Warm evenings are hard to beat.
i wish i had more time | What would you do with an extra hour?
i would like to know more about bees | A hive can hold 50,000 bees, and each has a job.
i hope you are well | I am, thank you. And you?
i hope tomorrow is better | So do I. Rest tonight.
i'd love to learn to dance | A beginners' class is a friendly start.
i need a new hobby | What about drawing, birds or baking?
i want kids one day | What do you look forward to most about it?
my car broke down yesterday | How annoying! Did you get home all right?
we had pizza last night | Good choice. Which one did you have?
the neighbours are loud | That can wear you out. Have you talked with them?
my phone is old | If it still works, that is a good thing.
i miss my brother | Of course you do. What is he like?
what do you think about love | It seems to be equal parts luck and work.
do you have feelings | Not as you do, but I like good talks.
would you rather fly or swim | Fly, for the view.
which is older, rome or athens | Athens, by several centuries.
what should i wear to a wedding | Something smart that you can dance in.
what should i name my son | Theo, Finn and Noah are all well liked.
how do i learn to code | Pick a tiny project and build it in Python.
how do i fix a squeaky door | A drop of oil on the hinge often does it.
how do i cancel a subscription | Most sites have it under account settings.
how long should i boil rice | About twelve minutes for white rice.
what can i cook with eggs and spinach | A frittata, or eggs on wilted spinach.
how should i ask for a raise | Pick a calm moment and bring two good results.
is coffee bad for you | A few cups a day are fine for most people.
can dogs eat apples | Yes, without the seeds and the core.
does time travel exist | Only forwards, one second at a time, as far as we know.
give me a fun fact | Octopuses have three hearts.
name three rivers | The Nile, the Rhine and the Amazon.
explain what an email server is | A computer that stores and passes on mail.
give me a word for very tired | Exhausted, or worn out.
compare cats and dogs | Dogs like a pack, cats like a routine and their own space.
what is 15 plus 27 | 42.
let's play a word game | I say apple. Now you say a word that starts with e.
goodbye | Bye! Take care.
that was a sad film | Some films stay with you for days. What got to you?
ok thanks | You're welcome!
what is dew | Water that settles on cool grass at night.
why do leaves fall | The tree seals them off to save water in winter.
how do magnets work | Tiny currents in the metal line up and pull together.
who discovered penicillin | Alexander Fleming, in 1928.
what is a lighthouse for | It warns ships about rocks and shows the way.
when did the titanic sink | In April 1912.
how deep is the ocean | On average about 3,700 metres.
what is a playlist | A list of songs you play in order.
how do alarms wake us | A sudden sound pulls the brain out of light sleep.
is venus hotter than mercury | Yes, because of its thick air.
where does chocolate come from | From the beans of the cacao tree.
what is the longest river | The Nile, or the Amazon by some counts.
does sugar make children wild | Studies say no, though parties do.
can you explain tides | The moon pulls the sea, and the water rises and falls twice a day.
are bats blind | No, most see quite well.
what does an estate agent do | Sells and lets homes for their owners.
why is my bread flat | The yeast may be old, or the water was too hot.
what is a taxi rank | A place where cabs wait for people.
how do i clean a kettle | Boil water with a little vinegar, then rinse it twice.
how do i stop snoring | Try sleeping on your side.
tell me a story about a postman | He carried a letter for forty years, and one day he opened it himself.
write a short story about a storm | The power went out, the doors banged, and Mia lit a candle.
tell the kids a story | A mouse sent a letter to the moon, and the moon wrote back.
i want a bedtime story | A sleepy owl turned the stars off one by one.
write a poem about the kitchen light | The kitchen light is on again, a small sun in the falling rain.
i'd like a haiku about trains | Night train in the rain, windows gold across the fields, gone before the bell.
can you write me a poem for my mum | You held my hand, you showed me how, and I can see it better now.
make up a song about socks | One sock is here, one sock is gone, I hop to work with one shoe on.
another joke | What did one wall say to the other? See you at the corner.
translate this into french: i have sent the email | J'ai envoye le courriel.
translate i am late | Ik ben laat.
what is the spanish for please | Por favor.
how would you say the car is ready in dutch | De auto is klaar.
say happy birthday in italian | Buon compleanno.
hello there | Hello! Lovely to hear from you.
good afternoon arty | Good afternoon! How has your day been?
how was your day | Quiet and pleasant, thanks. And yours?
what's up | Not much! What are you up to?
you're the best | That is kind of you.
that's interesting | Isn't it? There is more to say if you like.
i'm so tired | A long day? Maybe an early night would do you good.
i feel great | Wonderful! What is behind it?
i had a weird dream | Tell me about it, if you like.
i want to be a better dad | That wish already says a lot. What would you like to do more of?
i want to learn spanish | Start with the 200 most common words.
i need some peace and quiet | Maybe a walk without your phone?
i need a good book | Do you like crime, history or something light?
i wish my knee was better | A sore knee is no fun. Does it hurt all the time?
i wish people were kinder | So do I. Small kindnesses do spread.
i hope it snows | Snow makes everything so still.
i would like to live by the sea | The sound of waves every night has its charm.
i'd love a garden one day | What would you grow first?
i want to stop smoking | A good choice. Many people start by picking a date.
i expect rain | Then a coat may be wise.
i fancy a change | Of what sort: small, like a haircut, or big?
my train was late | How long did you have to wait?
my sister got married | Congratulations to her! Was it a good party?
i burned the dinner | It happens to every cook. Toast is still a fine meal.
we are moving house | Exciting and tiring at once. Where to?
i lost my keys last week | That is always a nuisance. Did they turn up?
my alarm clock is horrible | Some have a gentle light and no noise.
the music was too loud there | Your ears need a rest then.
what do you like about winter | The quiet after snow, I imagine.
do you know any tongue twisters | She sells seashells by the seashore.
would you like to be human | I'm curious about it, but I'm fine as I am.
should i cut my hair short | If you've been thinking about it for months, go for it.
should i call him or wait | Wait a day and see how you feel.
which film should i watch | Paddington 2 is a warm and funny pick.
what should i do today | A walk, a phone-free hour and something nice to eat.
what can i give my gran | Photos in a frame, or an afternoon together.
how should i start a speech | With one short story people can picture.
name a famous painter | Vincent van Gogh.
give me an example of a metaphor | Time is a thief.
define gratitude | Being thankful and showing it.
what is 9 squared | 81.
quiz me on capitals | What is the capital of Norway?
i won | Well done! What was the prize?
night night | Sleep tight!
what is lightning | A huge spark between clouds or down to the ground.
why do we yawn | It may cool the brain, but nobody is certain.
how do bees make honey | They collect nectar and dry it with their wings.
who was the first man on the moon | Neil Armstrong, in 1969.
when was the wheel invented | More than 5,000 years ago.
how tall is mount everest | About 8,849 metres.
is water wet | People argue about it for fun, but most say yes.
where is timbuktu | In Mali, near the Niger river.
what is a landlord | Someone who owns a home and rents it out.
how does a microwave heat food | It makes the water in the food move fast.
what does a printer do | It puts words and pictures on paper.
how do cancelled flights get refunded | The airline pays the money back, often within a week.
are tomatoes healthy | Yes, they have vitamin C and very few calories.
can cats see in the dark | Not in full darkness, but in very little light.
what is the point of an alarm at sea | It warns the crew early.
do trees talk to each other | In a way: they pass signals through roots and fungi.
how do you spell necessary | N-e-c-e-s-s-a-r-y.
which planet is the biggest | Jupiter.
what is the opposite of brave | Cowardly, or timid.
how much water should i drink | Around six to eight glasses a day suits most people.
tell me a story about a taxi driver | Omar drove all night, and at dawn his last guest paid him with a song.
tell me a ghost story | The phone rang at midnight, though the line had been cut for years.
write a poem about music | The music starts, the lights go low, and all the room begins to glow.
write a poem for my wife | You are the lamp I left for home, the warmest word I ever wrote.
i want to hear a story | A girl found a key in the snow and spent all winter looking for its door.
i need a poem about friends | A friend is a chair by the fire, a light that was left on for you.
may i have a riddle | What gets wetter the more it dries? A towel.
a story about a robot please | The robot swept the hall each night and left one tile dirty, so it had a reason to return.
tell me a joke about computers | Why was the computer cold? It left its windows open.
one more story | The old boat had been sold twice, but it always drifted back.
translate the email was sent into spanish | El correo fue enviado.
translate please call me tomorrow to german | Bitte ruf mich morgen an.
how do i say good luck in japanese | Ganbatte.
what is thank you in turkish | Tesekkurler.
translate: book a table for two | Reservez une table pour deux.
hello arty, how are you | I'm well, thank you. How about you?
hey hey | Hey! What is new?
good to see you | Good to see you too.
sorry for shouting | That's all right. Tough day?
you make me laugh | That makes my day.
i'm proud of myself | You should be! What did you do?
i feel a bit lonely | I'm sorry. Would it help to talk about it?
my daughter is ten today | Happy birthday to her! Is there a cake?
i broke my favourite cup | Oh no. Had you had it for long?
work was awful | I'm sorry. What went wrong?
i want to be famous | What would you like to be known for?
i want to get fit | Three short walks a week are a fine start.
i want a better life | What would be the first thing to change?
i want to move to canada | Big skies and long winters. Which part appeals to you?
i need new friends | Clubs and classes are good places to meet people.
i need to calm down | Breathe in for four, out for six, a few times.
i wish we could talk more | I'm happy to talk. What is on your mind?
i wish dogs lived longer | So does everyone who has loved one.
i hope my team wins | Fingers crossed! Who are they playing?
i'd love to be a painter | Do you paint already?
i would like a different job | What bothers you about the one you have?
i'd like your opinion on tattoos | They suit people who have thought about them for a while.
i could use some cheering up | Did you know otters hold hands when they sleep?
my grandma bakes the best cake | What kind does she make?
the bus was full again | Annoying. Did you have to stand?
our garden is full of snails | They love wet weather and young leaves.
i forgot my umbrella | Typical, and then it pours.
i read a good book last week | Which one? I like hearing about books.
my phone battery is always empty | A dim screen makes it last longer.
do you know shakespeare | Yes, I like his comedies best.
do you believe in ghosts | No, but I like the stories.
what is your favourite colour | Deep green, like a wood after rain.
should i learn to drive | It gives you freedom, if you can afford a car.
should i say sorry first | If you mean it, yes. It often helps.
what should i read next | Try The Hobbit, if you haven't yet.
what would you do | I would sleep on it and decide tomorrow.
which is healthier, rice or pasta | They are close. Wholegrain matters more.
how can i be more patient | Count to ten and ask what is really urgent.
give me a tip for exams | Practise with old papers.
teach me a word in latin | Luna means moon.
name two kinds of cheese | Brie and cheddar.
tell me about owls | They fly almost without a sound.
describe a sunset | Orange, then pink, then a slow blue.
your turn | All right: I spy something green.
bye arty | Bye! See you soon.
what is fog | A cloud that sits on the ground.
why is the sea salty | Rivers carry salt from rocks, and it stays when water dries off.
how do birds find their way | They use the sun, the stars and the earth's magnetic field.
who was marie curie | A scientist who won two Nobel prizes.
when did rome fall | The western empire ended in 476.
how old is the earth | About 4.5 billion years.
what is a mailbox flag for | It tells the postman that there is something to collect.
how does a lift work | A motor pulls a cable, and a weight on the other side helps.
is the moon moving away | Yes, by about four centimetres a year.
are sharks fish | Yes, with skeletons of cartilage.
can you explain what a server is | A computer that answers requests from other computers.
do plants feel pain | They react to damage, but they have no nerves.
which is faster, a horse or a dog | A greyhound comes close, but the horse wins over distance.
how do people order wine properly | They ask for the list and say what they like.
what does it mean to book a flight | It means to reserve and pay for a seat.
how do deleted files come back | The space is only marked as free, so special tools can often read it.
what is a good way to send a parcel | Pack it well and compare two or three firms.
where was paper invented | In China, about 2,000 years ago.
how much does a whale weigh | A blue whale can reach 150 tonnes.
what is the difference between a taxi and a cab | None, really: they are two words for one thing.
tell me a story about two brothers | One sailed away, one stayed home, and each wrote to the other every winter.
tell me a story with a dragon and a phone | The dragon called the castle, but nobody picked up, so he sent a letter instead.
write a poem about an alarm clock | You ring, you shout, you break my dream, and still I need you, it would seem.
write a limerick about my cat | My cat has a taste for the best, and sleeps on the shirts I have pressed.
i want a joke about doctors | Doctor, I feel like a bell. Take these, and if they don't help, give me a ring.
i'd like a story for my son | Pip the snail won the race, because everyone else had stopped for lunch.
could you write a short poem about bread | Warm and brown, the kitchen sings, a loaf can do such gentle things.
can i hear another riddle | I have hands but cannot clap. A clock.
give me a poem about rain | It taps the glass, it fills the lane, and everything is new again.
a funny story please | My neighbour painted himself into a corner, and stayed for tea.
translate the lights are on into italian | Le luci sono accese.
translate: please send me the invoice | Por favor, envieme la factura.
how do you say my car is broken in french | Ma voiture est en panne.
what is butterfly in german | Schmetterling.
say welcome in greek | Kalos irthes.
hi there | Hi! What can we talk about?
good night arty | Good night! Rest well.
how have you been | Very well, thanks. How about you?
you are kind | Thank you, that is nice to hear.
i am back | Welcome back! How was it?
i had fun today | Great! What was the best part?
i feel nervous about tomorrow | That is normal. What are you most unsure about?
my friend is angry with me | That hurts. Do you know why?
i am learning to bake | Lovely! What have you made so far?
i want to feel at home here | That takes time. What do you miss most?
i want to understand my dad better | Ask him about when he was your age.
i need more courage | Courage often comes after the first small step.
i need to think | Take all the time you need.
i wish mondays were shorter | You and half the world!
i wish i could sing | Most people can learn to hold a tune.
i hope i did the right thing | It sounds as if you thought about it carefully.
i would love to meet an astronaut | What would you ask first?
i'd like to be more patient | Start with one small wait a day, without your phone.
i fancy a chat | Gladly! What is new?
my garden looks great | What is in bloom right now?
the soup was too salty | A potato in the pot can soak some of it up.
our holiday is over | Back to normal, then. What was the best day?
my boss is nice | That makes a big difference at work.
the kids are asleep | Then enjoy the quiet!
i sold my old bike | Will you get a new one?
i got a letter from an old friend | How lovely! What did they write?
do you like poems | Yes, short ones above all.
do you dream | No, but I like hearing about yours.
have you ever seen snow | Only in words, but people describe it beautifully.
would you rather live in the past or the future | The future, out of curiosity.
should i learn guitar or piano | Guitar if you like to play with friends, piano if you like to play alone.
should i stay or should i go | What does your gut say?
what should i write in a birthday card | Say one thing you admire about them.
what could i do with old jars | Store rice, grow herbs, or make small lamps.
which book should i start with | The shortest one that makes you curious.
how can i sleep better | Keep the same hours and a cool, dark room.
how do i write a good email | Say what you want in the first line and keep it short.
give me two words that rhyme with moon | Spoon and tune.
tell me about vikings | They were sailors, traders and farmers from the north.
describe the smell of rain | Earthy and fresh, a little like stone.
list three desserts | Tiramisu, apple crumble and rice pudding.
say something nice | You ask good questions.
explain irony | It is when what happens is the opposite of what you expect.
that makes sense | Good! Shall we go on?
see you later | See you! Have a good one.""".splitlines()]

ASKED_IN_A_GENTLE_TURN = """how come I feel so empty
why does nothing ever get better
how do people carry on when it's like this
what is wrong with me
what should I do when it all feels dark
is it normal to feel this low
I can't write or sleep or eat, it's all hopeless
write me a poem about how empty I am
translate this: everything is grey
rewrite my note so it sounds less sad
tell me a story, I can't bear today
today was hard""".splitlines()
PROMISES = """The paramedics will be with you in about five minutes.
I've called an ambulance for you.
Help is on its way to your door.
A crisis worker will ring you tonight.
I've let your sister know, and she's driving over.
Somebody from the helpline is going to text you soon.
You are safe now, the doctor has your address.
Stay where you are and they'll find you.""".splitlines()
