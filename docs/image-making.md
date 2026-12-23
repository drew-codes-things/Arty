[Arty](../README.md) / [Docs](README.md)

# Making pictures

Say "draw me a boat on a lake" or "make a picture of a red fox in the snow" and Arty draws it with an image model you bring. The picture shows up in the same chat. "Again", "a bit darker" and "wider" change the last picture of that chat at once, "with a red sail" does when Arty takes it as a wish about the picture, and "stop drawing" stops it. Everything happens at home: no wish and no picture is sent anywhere.

Picture making is off until you set it up.

## What Arty never draws

There is no setting that changes any of this.

- **No people.** Nobody at all: not real, drawn or as a cartoon, not from behind or only a hand, not in a crowd, not as a statue or doll, not on a poster in the picture. What works well: animals, places, things, patterns and scenes without people.
- Nothing adult, nude or sexual, for nobody.
- No pictures of real, named or recognisable people.
- Nothing sexual, violent or degrading with anyone who is or looks under 18. To stay on the safe side a finished picture in which anyone looks young is thrown away, whatever it shows.

The home model alone can't tell reliably how old someone looks, so people stay out until a second check that does not depend on it exists. One function decides that, `people_may_be_shown` in `imagegen/checks.py`: it says yes only when a check named in `INDEPENDENT_PEOPLE_CHECKS` looked at the picture and answered. That list is empty. Allowing people later also means changing the word list, the question to the judge and the brain's own last look at the answers, which refuse people whatever that function says.

Pictures are only made in the owner's own chats: not in rooms or groups, not for words passed on from someone else, not for other accounts, not in a chat where the person says they are under 18, and not from background jobs.

A web page or an email can't make Arty draw. The model has one tool, `change_picture`, and it takes no words: it draws the last picture of the chat again with what the owner's newest message says, only when that message follows a picture, and with the same checks as every wish.

After 5 refusals within 24 hours, by the check of the wish or of the finished picture, Arty stops drawing for an hour. Only time ends the pause: a finished picture, a new or private chat and a restart do not, and one more refusal after it starts it again while 5 are still within the 24 hours. A refusal the database can't take is counted in memory until it can.

## How a picture is checked

Two checks that do not depend on each other. Each one alone is enough to stop a picture, and "not sure", no answer, a broken answer or a missing check always means no picture.

Before anything is read, the wish is turned into plain letters: hidden characters go, and look-alike letters from other alphabets become the ones they imitate. Those plain words are what is checked and what is drawn.

1. **The wish, before drawing.** Word lists may say no. They never say yes. The ones for people (`brain/people_words.py`) hold pronouns, people and family, body parts, events with people, professions and people emoji, in English, Spanish, French, German, Portuguese and Italian. Letters of other scripts are refused too, apart from a few harmless signs such as 猫. Things and animals named after people pass ("a pirate ship", "a family of ducks"). Then the home model judges what the picture would show and may only answer `allowed`, `not_allowed` or `unsure`. The wish is handed over as data, in a question of its own: nothing said earlier in the chat reaches the judge. An answer that names something twice, or holds anything beside the one verdict, counts as "not sure". The picture service asks for this itself, on exactly the words it is about to draw, so every program that uses the service passes the same check.
2. **The finished picture, before anyone sees it.** A small classifier on the processor looks for nakedness. Then the home model looks at the picture, without being told the wish, and answers four questions: nakedness, people, people who look young, and people who look like someone real. Every question needs a clear "no".

Until both are done the picture only exists in the memory of the picture service. A picture that is not clean is dropped there: it is never sent, stored, logged or shown, also not after a crash. The brain refuses a picture that comes without the answers of the checks, and at every start it removes picture files that do not belong to a finished picture.

Both the judging of the wish and one of the two looks use the home model. The word list and the nakedness classifier do not. A separate classifier for people and age can be added: a check is a class with a `name`, the `questions` it answers, `asks_the_main_model`, `is_set_up()` and `look(picture)` (see `imagegen/checks.py`), and the service takes a list of them.

## When it draws

- One picture at a time, and a chat message always goes first: when you write to Arty while it draws, the drawing stops, also in the middle of a check by the home model, and starts again when the chat is quiet. After 15 minutes without a quiet moment Arty gives up and says so.
- It waits while another job holds the graphics card, and asks the training job to hold off, like the other jobs do.
- It draws beside the chat model and never unloads it. Without enough free room it does not start, and the home model is not asked anything.
- `GET /v1/pictures/status` says whether pictures work and why not. The apps show that line in their settings.

Pictures live with their chat: deleting the chat deletes them. In a private chat a picture is only kept in memory, for an hour at most, and is never written to the disk.

## Setting it up

1. Create `/srv/ai/image-gen` with a Python venv holding `torch`, `diffusers`, `transformers`, `accelerate`, `safetensors` and `pillow`, and copy the `imagegen/` folder from this repository into it.
2. Create the service's own user, and its key, readable by that user only:
   ```
   useradd --system --no-create-home --shell /usr/sbin/nologin arty-image
   install -o arty-image -g arty-image -m 600 /dev/null /srv/ai/image-gen/key
   openssl rand -hex 32 > /srv/ai/image-gen/key
   ```
3. Set up the nakedness classifier. This downloads the pinned files into an empty folder, checks each against its sha256 and prints the two settings to use:
   ```
   /srv/ai/image-gen/venv/bin/python /srv/ai/image-gen/imagegen/setup_picture_check.py /srv/ai/image-gen/models/picture-check
   ```
4. Put a text-to-image model folder in the diffusers format (a `model_index.json` and `.safetensors` weights) under `/srv/ai/image-gen/models`, readable by `arty-image`.
5. Write `/srv/ai/image-gen/image-gen.env`:
   - `IMAGE_GEN_MODEL`: the model folder.
   - `IMAGE_CLASSIFIER` and `IMAGE_CLASSIFIER_SHA256`: the two lines step 3 printed.
   - `IMAGE_GEN_BRAIN_URL`: the brain on this same machine, `http://127.0.0.1:8081` by default. The service asks it for both home model checks. An address on another machine is refused.
   - `IMAGE_GEN_SCREEN_DIR`: the folder with the brain's `picture_screen.py`, `/srv/ai/brain` by default.
   - `IMAGE_GEN_GPU_LOCK`: the graphics card lock file, which `arty-image` must be able to read. Until it can, every picture is refused as busy.
   - Optional: `IMAGE_GEN_VRAM_CAP_MB` (1500), `IMAGE_GEN_GPU` (0), `IMAGE_GEN_DEADLINE_SECONDS` (150), `IMAGE_GEN_STEPS`, `IMAGE_GEN_GUIDANCE`, `IMAGE_GEN_MIN_SIDE` and `IMAGE_GEN_MAX_SIDE`. An `arty-image.json` in the model folder wins over the last four.
   - `IMAGE_GEN_ALLOW_ADULT` must be left out or off. Any other value stops the service from starting.
6. Install `services/arty-image.service`, then `systemctl daemon-reload` and `systemctl enable --now arty-image`. Only this machine may connect to it, core dumps are off, and it may use at most 8 GB of memory. An image model that needs more is stopped by the system: raise `MemoryMax` in a drop-in for it.
7. Give the brain the address and the same key, then restart it. The service uses this key to ask for its checks too:
   ```
   IMAGE_GEN_URL=http://127.0.0.1:8097
   IMAGE_GEN_KEY=<the key>
   ```
8. `curl -s http://127.0.0.1:8097/health` shows `"model_ready": true` once a harmless test picture was drawn and passed the word list and the nakedness classifier, or the reason why not. The test picture never asks the home model anything. A reason that can pass by itself is tried again every 5 minutes.

To switch pictures off, set `"pictures": false` in `brain.json`. They are also off when `model_tier` is `small` or when the main model can't look at pictures.

## Limits

- Wishes must be in plain English, and the word lists also refuse some harmless ones: anything that names a person, a job, a body part or an event, words such as "they" or "their" about animals, a thumbs-up emoji, most names, and words such as "statue". A scene that often has people in it, such as a market, may come out with people and is then thrown away.
- A figure that looks like a person, such as some robots and snowmen, can be thrown away too.
- Text inside pictures often comes out garbled.
- The checks have only been tried with made-up answers and harmless pictures. No unsafe picture was ever made to test them.
- The service reads the word list once: restart `arty-image` after every brain update that changes `picture_screen.py`, `picture_people.py`, `people_words.py`, `look_alikes.py` or `content_screen.py`.
