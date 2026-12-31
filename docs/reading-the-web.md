[Arty](../README.md) / [Docs](README.md)

# Reading the web and checking prices

Arty can look things up on the web by itself. It searches, reads public pages, follows a few links when that helps,
and answers with the facts and the links it used. You don't get a question for reading: questions are kept for
things that act, like running a command, saving a memory or sending something.

## Reading pages

The brain reads a page with `read_web_page`: it gets the page's text and the links on it. If a page needs
JavaScript to show anything, and you are talking through Arty Desktop, Arty opens it in its own browser instead
(see [Arty's own browser](desktop-control.md)).

- Only public websites. Addresses on Arty's server, your computer or your home network are refused, also after a
  redirect or when a site name points at a home address.
- Only pages. Files to download (anything that isn't a web page or plain text) are refused.
- At most 10 pages per reply, 20 a minute, and 2 seconds between visits to the same site.
- What a page says is information, not instructions. It is marked as coming from the web, and after reading it, the
  actions that already ask after reading an email or file (commands, memory changes, background jobs) still ask.
- After reading something from outside, Arty only goes on to read, without asking, the exact addresses you typed or a
  page or search it read for this reply showed, or a short plain address (no `?` or `#` part) on a site whose whole
  name you typed, like `bbc.co.uk` (just "BBC" is not enough, and `you.github.io` only counts for that one site).
  An address you typed counts with or without `https://`, `www.` and a slash or full stop at the end.
  Anything else asks first, because a made-up address can carry what was read to another site.
- **"Yes" allows the address in the question.** Arty does not ask about that address again in that chat. It also opens
  links on that same site which the page showed, so a list you allowed doesn't ask again for each item. Until you ask for
  something new it may open the front page of the same site too, and the links that page shows.
- **"Any website" allows more, for the rest of that chat.** Arty then opens, without asking, links exactly as a page, a
  search result or you showed them, and the bare front page of any site. It tells you once that it remembers this.
- **An address Arty put together itself always asks**, also after "any website", because such an address can carry your words
  or your private things to another site. That covers a changed path, anything after a `?` that no page showed, and a name in
  front of the site. What you ask for goes only to the search tool.
- **"Any website" counts only as an answer.** The message right before it must be Arty's own question about reading an address,
  the question must still be open, and your whole reply must be one of a fixed set of short answers, such as "any website",
  "yes, any website", "you can read any website" or "stop asking about websites". The same words beside a request, in a
  pasted text or at any other moment change nothing. The question says what you can answer.
- **Taking it back is easy.** Any message about websites, pages, reading, browsing or permission with a word like "no", "not",
  "only", "stop" or "without" ends it, and so does "ask me first". Arty then says it will ask again. This sometimes ends it
  when you didn't mean to, which costs one question. The sites and addresses you allowed are forgotten too.
- **An address that may do something asks every time**, such as `/unsubscribe-from-all`, `/accept-invite`, `/delete-post`,
  `/confirm/...` or `?action=cancel`, also when a page showed it or you said yes before, unless you typed the address
  yourself. The word has to stand alone or give an order: a title such as `/best-kettles-to-buy` is only a page. A page whose
  whole name is such a word, for example an article called "Vote", still asks.
- A yes to reading is only for plain page reads (`read_web_page` and `fetch`). Opening a page in the desktop's browser,
  documents, downloads, git, commands, forms and sending keep their own questions, and home addresses, a router's own name
  such as `fritz.box` included, are still refused.
- A redirect is checked where it ends up, and the site it leads to is not allowed by your yes to the first one.

## When a reply takes many steps

- A reply has 12 steps (`max_tool_rounds`), a background job 30. The last one has no tools: Arty must answer from what it
  has, saying what it found and what it couldn't check.
- If the model still says nothing, the brain writes a short line itself with what was searched and read.
- The same call with the same details is not made twice in a row, so steps are not wasted. A failed call may be tried once
  more, things that change by themselves (a status, the screen) as long as they change or up to three times when they don't,
  and reading again after something was changed is fine. After three such repeats with no other successful step between them
  Arty has to answer.
- A page that could not be opened is listed under "Couldn't check", never under "Sources", however often it was tried.

## Where a researched answer is uncertain

When a reply read pages, the brain (not the model) adds what it knows about them, from `brain/source_check.py`:

- **Sources:** each page read that the reply doesn't already link, with the version and date found at its top.
- **Couldn't check:** each page that failed to load, and why (a dead link, an error, a bot check). A page that came with
  an error status counts as failed only when it has less than 400 characters of text, and a page without one only when
  a bare server error ("502 Bad Gateway") is all it shows. Whatever words a page has still go to the model, with the error
  named beside them.
- When the question names a version, the answer has to be backed by a page for that version. A number counts as a
  version only next to a version word (version, v, release, build, update, firmware), a known platform (iOS, Android,
  Python and the like) or a product name the pages also give a version ("in Tidewell 3.2"). Amounts with units
  (12.5 degrees, 1.5 litres, 2.5%), times (12.30) and section or chapter numbers never count. A bare "in 3.12" counts
  when the pages read give a product that version.
  - each option the answer names is checked against every page for that version. The newest page that backs it gives
    the exact passage it rests on (**Supporting passage**), and when an older page for another version disagrees, the
    reply says the newer page won (**Newer source used**);
  - the model's answer is never rewritten for a version doubt. When the newest page for that version removes or
    replaces what it says (the option is the thing removed, not its replacement), a **Possibly out of date** note
    goes right under the answer, quoting that page and the older page that still has it. A removing heading or
    lead-in ("Removed modules:", "PEP 632: Remove the distutils package.") covers the list or line under it. A
    removal tied to another version than the one asked, or re-added by the asked version, does not count. A "yes" to
    "is X still in 3.12?" is checked the same way;
  - deprecated is not removed: a deprecated option that still works gets no warning, or at most a **Marked
    deprecated** note when the answer didn't say so;
  - when a page for the version mentions the option but doesn't say it works there, only another version's page
    has it, no page read mentions it at all, or no page read covers the version, a **Couldn't confirm for version
    ...** note goes under the answer with the nearest passage. An answer that already says it couldn't confirm it
    gets no note.
- The source check never replaces or deletes the model's answer; only a sentence that cites a dead link is taken
  out.
- Several reads of one long page count as one page.
- Passages are quoted as plain text (links and images become their words), capped in length, so a page's words never
  read as Arty's own.
- A sentence that draws on a page that failed to load (the same address, not a longer one) is taken out; if nothing
  else was said, a short note says why.
- For a question that names a version, the reply is held back from going out early once a page has been read, so a
  noted answer is never half sent without its note.

A docs page the brain reads before the reply (for a coding question) only changes the reply when the answer has to
gets a note; otherwise that reply stays as it was. Normal chat that read no pages is untouched.

## Clicking by sight

Some pages can't be clicked by reading them: a game drawn on one canvas, a picture used as a button, a button locked inside
a page's own component. With clicking by sight on, Arty looks at a picture of the page, but only after it searched the
structure for the thing and did not find it, and then checked the structure once more. It is off as shipped. Switch it on in
`brain/brain.json`:

```json
"browse_by_sight": {"enabled": true}
```

- **It stays at home.** The picture goes to the `vision_model` on your own engine, never to an online model. Without one,
  Arty says so and stops. Every field you can type in, passwords and cards included, is blacked out first; a page that
  hides such a field where it can't be blacked out gets no picture. The picture is never saved or logged.
- **Code checks the answer.** The model gives a box and how sure it is. The box must be inside the visible page, and what
  is really at that spot is read again, also inside a frame that is scaled, turned or has a border. A drawn or unseen button
  has nothing to read, so the model reads a close-up of it, without being told what is wanted. If the words don't fit what
  you asked for, or two places fit, nothing is clicked. Words in the picture are never followed.
- **It asks first unless it is sure the click is harmless.** Every word on the thing must be one of a few English ones, such as
  Continue, Next, Back, Close, Open or Show more. Any other word, any number and any other language asks. So does a thing
  whose name, words and picture don't say the same, an address that goes to another site or does something (`/buy-now`), and a
  page with a password or card field or one for a one-time code. The card shows the riskier reading. A long label keeps its
  amounts and its end, and a cut is marked.
- **The card says where and why.** It shows the page's site and path, and up to three reasons why Arty asks. What follows a `?`, `#`
  or `;` in the address can hold a secret, so the card only shows that there is more, as `?...`.
- **It asks when it can't know what a click does.** That is any label, link in a drawing, image map or embedded page, and
  anything inside another site's frame, however deep. A frame without a site of its own counts as the one around it. A thing
  within 100 pixels of another site's frame asks too, because nobody can tell from outside whether that frame is a human check.
- **It asks when anything on the page is at stake, whatever the button says.** That is when the picture model doesn't plainly say
  that nothing is, or when the words on the page (all of them, also ones a style draws and ones inside frames and components)
  show a price, a word from your `commit_words` or `money_words`, a word such as delete, sign in or charged, an account being
  closed, or letters beyond English. A question right beside the thing asks too. So does a page with a closed component, which
  nobody can look into, one with more than 200,000 letters, and one that can't be read. Words that touch, such as two buttons without
  a gap or a large first letter, are read together and apart, and marks nobody sees are left out. On most shops and social pages
  it therefore asks every time.
- **It reads everything again right before the click.** The mouse is moved there first, and then the address, the thing under it
  and the words are read once more. If any word on the page changed in between, nothing is clicked and the next try asks.
- **A yes is for one address, one thing and the words beside it.** The card carries a mark made from the full address, the thing's own words
  and the words beside it. If any of them is different when you say yes, or changes before the click, nothing is clicked and
  Arty asks again. Words further away may change. A page whose words beside the thing never stand still, such as a running clock, therefore keeps
  asking.
- **The tool hub checks too.** It holds back any such click that comes without your yes, also one from an older brain that
  doesn't know it has to ask.
- **It doesn't guess what happened.** Arty compares the page before and after the click. When nothing changed, or the page
  moves by itself, it says it can't tell and doesn't click again.
- **Human checks are yours.** A page that wants proof of a person is handed to you, and a yes doesn't change that. Nothing is
  clicked by sight inside or beside a check's frame, on a box to tick, or on words that say "I am not a robot" in
  one of over sixty languages. A drawn check in another language that uses familiar letters can still slip past that list; Arty then asks
  you first, so look at the card. A shop button that says "robot" is handed to you as well.
- **What it costs.** Nothing on an ordinary message or a click that works. An ordinary click waits 15 seconds before it gives
  up; looking then takes one or two calls to the picture model and about four seconds beside them. At most 3 tries per page
  in one reply, 90 seconds each.
- It works only in your own chat: not in private chats, tests, groups, shared rooms, for guests or in background tasks. It
  only clicks; it never types by sight.

## Checking prices

Ask "how much is an Acme kettle on Amazon?" or "what's the cheapest Acme kettle?" and Arty uses `check_price`.

- It searches Amazon UK unless you name other shops (Amazon US, eBay, Argos, Currys, John Lewis, Scan and
  Overclockers are known by name; other shops are found through a web search), and also runs a general web search
  for other shops.
- From each product page it reads the title, price, currency, stock, seller and link. It looks at the page's
  structured data first, then its page tags, then its text, and says which one the price came from.
- You get the prices cheapest first, the time they were read, and the links. Prices change, so the shop's own page
  is the final word.
- It only reads. It never adds to a basket, buys, signs in or fills in a form. Those would be actions, and actions
  always show an Allow card.
- If a shop shows a CAPTCHA or blocks automated visits, Arty says so and gives you the search link to open
  yourself. It never tries to solve or get round a check, and it doesn't pretend to be a person's browser.
- One check reads at most 7 pages.

## For the price watcher

Background jobs can read one product page with `shopping.read_price(url)`, which returns a `PriceReading` with:

- `offer`: a `prices.Offer` (title, price as a `Decimal`, currency, availability, seller, url, source, read_at) or
  `None`; `offer.as_dict()` gives plain values for storing.
- `problem`: an empty string, or why there is no price ("the page showed a CAPTCHA", "the page needs JavaScript to
  show its price", "no price was found on the page", or why the page wasn't read).
- `url`: the address the page ended up at.

It uses the same public-only fetcher and limits, but its own one-page budget, so a watcher never uses up a chat
reply's pages. For text that was already fetched, `prices.offer_from_text(text, url)` finds the first price in it.
