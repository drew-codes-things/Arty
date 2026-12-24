[Arty](../README.md) / [Docs](README.md) / Grading a website

# Grading a website

Ask "grade example.com" and Arty opens that one page in its browser on Arty's PC and gives two scores out of 10, never added up:
how it looks and what works. Each comes with its reasons. It is off until you set `"site_grading": {"enabled": true}` in
`brain/brain.json` and deploy.

## How it looks

Measured by code at two sizes, 1280 by 800 and 390 by 844:

| Check | Counted as wrong |
|---|---|
| Contrast | Text under 4.5 to 1 with its background, or 3 to 1 for large text. Text over a picture or a gradient is not judged, and Arty says how many |
| Cut off | Text cut by its own box or by the side of the screen |
| Overlap | Text lying over other text |
| Sideways scrolling | A page wider than the screen, or one that is not made for phones |
| Tap size (phone) | A button or link under 24 by 24 pixels, except links inside a text |
| Missing alt text | A picture without an `alt` |
| Pictures | A picture that did not load |

The score starts at 10. For each check the worse size counts, and the score is multiplied by 1 minus the share that is wrong times
its weight (contrast 1, cut off and overlap 0.8, pictures 0.5, sideways scrolling and tap size 0.4, alt text 0.3). With anything
wrong it is at most 9.

The picture model at home also gives a number from two screenshots. That is shown apart, as an opinion. It changes neither score,
and words on the page can sway it.

## What works

Arty presses buttons and menus, types made-up words into fields, checks that links on the same site answer, and asks the browser
whether a form refuses empty or wrong input without sending it. For each it says what it expected and what happened. The score is
the share that worked, with each other console error counted as one thing that did not. "Works" means that something happened, not
that it was the right thing.

## What it never does

- It uses a throwaway Chrome of its own, without your sign-ins, and closes it afterwards.
- It never sends a form, chooses a file, or fills in passwords or card details.
- It does not press anything named like paying, buying, sending, posting, deleting, signing in or accepting. These are the words
  Arty's browser asks you about, plus more, also in some other languages. A button without a name is not pressed either.
- A name can be wrong, so that Chrome can reach the internet only through one gate, a small proxy on Arty's PC. Everything goes
  through it: the page, new windows, frames of other sites and all kinds of background workers. Only reading requests (GET and HEAD)
  pass. Whatever wants to send something is stopped and listed as not tried, and so are live connections and addresses that look like
  they sign in, pay or delete. Workers that stay behind a page (service workers) are never installed.
- The gate looks up each address itself and connects only to public ones, so a page, a redirect or a name that leads to your home
  network is refused. So are the public addresses of the networks Arty's PC is in and of its gateways, as far as the PC's own network
  tables name them. The public address a router keeps to itself is not in those tables. It reads https with
  a certificate made for that one check, and checks the site's own certificate itself.
- Web calls (WebRTC) would go past the gate, so the page and its frames do not get them.
- The gate counts all that a site sends and every request, refused or not. When the check ends, it closes every connection.
- It does not leave the site, and never opens your own apps or Arty's PC itself.
- A page on your home network is graded only when your message is a plain request with its exact address and nothing else, such as
  "grade http://192.168.7.20:8080/", "can you check 192.168.7.20:8080 please?" or "bewerte http://[fd00::1]:8080/". Quotes, names, other
  sentences or a second line do not count; then nothing is opened and Arty asks you once, with the full address. After a plain request only
  that scheme, host and port are open. An Allow card, a background task or another app cannot do this.
- Text on the page is information. It cannot change a score or make Arty press something.

Everything left out is listed as not tried. Your own message must name the address; otherwise Arty asks first with an Allow card.

## Limits

One page, 40 controls, 15 links and about 90 seconds, and at most 200 page loads or windows, 5000 files, 200 MB and 1024 MB of
memory. A page that stops answering or passes a limit is closed, and the report says which. Not covered:
the contents of frames and shadow roots, hover-only menus, drag and drop, reactions slower than 1.5 seconds, and anything behind a
sign-in. Answers packed in another way than gzip can't be read. A page that answers reading requests by changing something can still do that, as with any visitor.
