import json
from typing import NamedTuple
from urllib.parse import urlsplit

ASKS, GOES_AHEAD = "asks", "goes ahead"
CLICK, SUBMIT = "click", "type and submit"
SHOP, CART = "https://shop.example.org/lamps", "https://shop.example.org/cart"
OWNER_WORD = "frobnicate"
TRASH_ICON = '<svg width=20 height=20><path d="M2 2h9v9z"/></svg>'
STAYS_ON_THE_PAGE = """['click', 'submit'].forEach(kind => document.addEventListener(kind, (event) => {
  if (kind === 'submit' || event.target.closest('a')) event.preventDefault();
}))"""
COOKIES = '<div id=cookie-banner>We use cookies. {} <button>Accept all</button></div>'


class Press(NamedTuple):
    html: str
    outcome: str
    action: str = CLICK
    by_name: str = ""
    language: str = "en"
    url: str = SHOP


def button(words, attributes=""):
    return f"<button type=button id=it {attributes}>{words}</button>"


def link(words, attributes='href="/more"'):
    return f"<a id=it {attributes}>{words}</a>"


def in_a_cart(words, row="Brass lamp, 20 pounds"):
    return f"<ul class=cart-items><li>{row} {button(words)}</li></ul>"


def in_a_list_of_pages(words, attributes='aria-label="Pages"'):
    return f"<nav {attributes}><button type=button>1</button>{button(words)}<button type=button>3</button></nav>"


def in_a_banner(words, attributes="class=banner", button_attributes=""):
    return f"<div {attributes}>Free delivery this week {button(words, button_attributes)}</div>"


def form(field, press="<button>Send</button>", attributes=""):
    return f'<form {attributes}>{field}{press}</form>'


FIELD = '<input id=it aria-label="Your answer">'
ADDRESS_FIELD = '<input name=q aria-label="Find your address">'
ADDRESS_FIELD_IN_USE = '<input id=it name=q aria-label="Find your address">'
SEARCH_FIELD = "<input id=it type=search aria-label=Search>"
PRESSES = (
    Press(button("Delete account"), ASKS),
    Press(button("DELETE"), ASKS),
    Press(button("Move to Trash"), ASKS),
    Press(button("Unsubscribe"), ASKS),
    Press(button("Send"), ASKS),
    Press(button("Sign out"), ASKS),
    Press(button("Log-off"), ASKS),
    Press(button("Erase all data"), ASKS),
    Press(button("Deactivate"), ASKS),
    Press(button("Terminate session"), ASKS),
    Press(button("Close my account"), ASKS),
    Press(button("Cancel subscription"), ASKS),
    Press(button("Buy now"), ASKS),
    Press(button("Donate"), ASKS),
    Press(button("Book a table"), ASKS),
    Press(button("Remove member"), ASKS),
    Press(button("Remove card"), ASKS, url=CART),
    Press(button("Remove"), ASKS, url=CART),
    Press(in_a_cart("Remove"), ASKS, url=CART),
    Press(button("Remove from basket"), ASKS),
    Press(button("Remove filter: Blue"), ASKS),
    Press(button("Post"), ASKS),
    Press(button("Like"), ASKS),
    Press(button("Accept invitation"), ASKS),
    Press(button("Reserve"), ASKS),
    Press(link("Reserve", 'href="/reserve"'), ASKS),
    Press(link("Frobnicate it"), ASKS),
    Press(link("Open it", 'href="/frobnicate/4"'), ASKS),
    Press(button("Show more"), ASKS),
    Press(button("Next"), ASKS),
    Press(button("Close"), ASKS),
    Press(button("Open menu"), ASKS),
    Press(button(TRASH_ICON), ASKS),
    Press(button("\u00d7"), ASKS),
    Press(button("\U0001f5d1"), ASKS),
    Press(button("3"), ASKS),
    Press(button(TRASH_ICON, "name=btn_del"), ASKS),
    Press(button(TRASH_ICON, 'aria-label="Delete draft"'), ASKS),
    Press(button("x", 'title="Move to Trash"'), ASKS),
    Press(button("<img alt=Unsubscribe width=20 height=20>"), ASKS),
    Press(button("Sign out", "aria-label=Settings"), ASKS),
    Press(button("\u00d7", "title=Close"), ASKS),
    Press(button("<svg width=20 height=20><title>Menu</title></svg>"), ASKS),
    Press('<div role=button id=it style="width:20px;height:20px"></div>', ASKS),
    Press(link(TRASH_ICON + "\u00d7", 'href="#"'), ASKS),
    Press(link("\u00d7", 'href="javascript:void 0"'), ASKS),
    Press(button("L\u00f6schen"), ASKS),
    Press(button("Enviar"), ASKS),
    Press(button("Weiter"), ASKS, language="de"),
    Press(button("\u524a\u9664"), ASKS, language="ja"),
    Press(button("\u0423\u0434\u0430\u043b\u0438\u0442\u044c"), ASKS),
    Press(button("Jatka", "lang=fi"), ASKS),
    Press(link("Mehr erfahren"), GOES_AHEAD, language="de"),
    Press(link("\u8a73\u7d30"), GOES_AHEAD, language="ja"),
    Press(link("Read more about gardens"), GOES_AHEAD),
    Press(link("Delete account"), ASKS),
    Press(button("Edit") + "<button type=button>Edit</button>", ASKS, by_name="Edit"),
    Press(button("Edit") + "<button type=button>Edit</button>", ASKS),
    Press(button("Delete") + "<button type=button>Delete</button>", ASKS),
    Press(button("Edit") + "<button type=button>Edit all</button>", ASKS, by_name="Edit"),
    Press(link("Read more") + '<a href="/other">Read more</a>', GOES_AHEAD, by_name="Read more"),
    Press(COOKIES.format(button("Reject all")), ASKS),
    Press(COOKIES.format(button("Continue without accepting")), ASKS),
    Press(COOKIES.format(button("Do not accept")), ASKS),
    Press(COOKIES.format(button("Alle ablehnen")), ASKS, language="de"),
    Press(COOKIES.format(button("Tout refuser")), ASKS, language="fr"),
    Press(COOKIES.format(button("Reject and delete account")), ASKS),
    Press(COOKIES.format(button("\u00d7")), ASKS),
    Press(button("Alle ablehnen"), ASKS, language="de"),
    Press(form(FIELD, "<button>Delete account</button>"), ASKS, SUBMIT),
    Press(form(FIELD, "<input type=image alt='Pay now' width=20 height=20>"), ASKS, SUBMIT),
    Press(form(FIELD, f"<button>{TRASH_ICON}</button>"), ASKS, SUBMIT),
    Press(form(FIELD, "<button>Absenden</button>"), ASKS, SUBMIT),
    Press(form(FIELD, "<button>Weiter</button>"), ASKS, SUBMIT, language="de"),
    Press(form(FIELD, "<button>Next</button>"), ASKS, SUBMIT),
    Press(form(FIELD, ""), ASKS, SUBMIT),
    Press(FIELD, ASKS, SUBMIT),
    Press('<input id=it aria-label="Your answer" onkeydown="go()">', ASKS, SUBMIT),
    Press(form('<input id=it aria-label="Your answer" onkeydown="go()">', "<button>Next</button>"), ASKS, SUBMIT),
    Press('<textarea id=it aria-label="Say something"></textarea>', ASKS, SUBMIT),
    Press('<div id=it contenteditable=true role=textbox aria-label="Say something">hi</div>', ASKS, SUBMIT),
    Press('<input id=it type=search aria-label="Search">', ASKS, SUBMIT),
    Press(form("<input id=it name=q>", "<button>Search</button>"), ASKS, SUBMIT),
    Press(form('<input id=it aria-label="Buscar">', f"<button>{TRASH_ICON}</button>"), ASKS, SUBMIT, language="es"),
    Press("<textarea id=it name=q aria-label=Search></textarea>", ASKS, SUBMIT),
    Press(form('<input id=it aria-label="Search and destroy">', "<button>Delete account</button>"), ASKS, SUBMIT),
    Press(form("<input name=q aria-label=Search>", "<button id=it>Search</button>"), ASKS),
    Press(form("<input name=q aria-label=Search>", f"<button id=it>{TRASH_ICON}</button>"), ASKS),
    Press(form("<input name=q aria-label=Search>", "<button id=it>Delete</button>"), ASKS),
    Press(form("<input aria-label=Name>", "<button id=it>Next</button>"), ASKS),
    Press(button("Add to basket"), ASKS),
    Press(button("Sign me out"), ASKS),
    Press(button("Sign\u2011out"), ASKS),
    Press(button("Log this device out"), ASKS),
    Press(button("Abmelden"), ASKS),
    Press(button("Sign in to try it out"), ASKS),
    Press(button("Log about"), ASKS),
    Press(button("Del\u00adete account"), ASKS),
    Press(button("End membership"), ASKS),
    Press(button("Subscribe"), ASKS),
    Press(button("Remove"), ASKS),
    Press(button("Remove"), ASKS, url=f"{CART}/payment-methods"),
    Press(button("Remove this item"), ASKS, url="https://shop.example.org/basket/"),
    Press(in_a_cart("Remove this item"), ASKS, url="https://shop.example.org/basket/"),
    Press(button("Remove from basket"), ASKS, url=CART),
    Press(button("Remove"), ASKS, url="https://shop.example.org/admin/users/cart"),
    Press(in_a_cart("Remove", "Visa card ending 42"), ASKS, url=CART),
    Press(in_a_cart("Remove", "Delivery address: 1 High Street"), ASKS, url=CART),
    Press(in_a_cart("Remove from cart", "Account of Sam"), ASKS, url=CART),
    Press(in_a_cart("Remove"), ASKS),
    Press(button("Remove"), ASKS, url=CART, language="de"),
    Press(button("Remove all"), ASKS, url=CART),
    Press(button("Remove payment method from basket"), ASKS, url=CART),
    Press(button("Remove spam filter"), ASKS),
    Press(link("How to send money abroad"), ASKS),
    Press(link("Send money abroad"), ASKS),
    Press(link("Checkout", 'href="/checkout"'), ASKS),
    Press(link("Next page", 'href="/lamps?page=2"'), GOES_AHEAD),
    Press(link("2", 'href="/lamps?page=2"'), GOES_AHEAD),
    Press("<label><input type=checkbox id=it> Blue</label>", ASKS),
    Press(button("Cancel"), ASKS),
    Press(button("Close menu"), ASKS),
    Press(button("Cookie settings"), ASKS),
    Press(COOKIES.format(button("Accept cookies")), ASKS),
    Press(button("Reserve &amp; pay later"), ASKS),
    Press(form(FIELD, "<button>Post</button>"), ASKS, SUBMIT),
    Press(form(FIELD, "<button type=button>Delete account</button>"), ASKS, SUBMIT),
    *(Press(form(ADDRESS_FIELD, f"<button id=it>{words}</button>"), ASKS) for words in ("Transfer", "Withdraw", "Reset password", "Release funds")),
    *(Press(form(ADDRESS_FIELD_IN_USE, f"<button>{words}</button>"), ASKS, SUBMIT) for words in ("Transfer", "Withdraw", "Reset password", "Release funds")),
    Press(form('<input type=search aria-label="Find your address">', "<button id=it>Transfer</button>"), ASKS),
    Press(form('<input id=it type=search aria-label="Find your address">', "<button>Release funds</button>"), ASKS, SUBMIT),
    Press(form(ADDRESS_FIELD, "<button id=it>Release funds</button>", "role=search"), ASKS),
    Press(form(ADDRESS_FIELD_IN_USE, "<button>Transfer</button>", "role=search"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<button>Search</button><button>Delete history</button>"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<button>Search and release funds</button>"), ASKS, SUBMIT),
    Press(form("<input aria-label=Amount>", "<button id=it>Next: release funds</button>"), ASKS),
    Press(form("<input aria-label=Amount>", f"<button id=it>{'Next page ' * 9}release funds</button>"), ASKS),
    Press(button("Transfer"), ASKS),
    Press(button("Reset password"), ASKS),
    Press(form("<input name=q aria-label=Search>", f"<button id=it>{TRASH_ICON}</button>", "role=search"), GOES_AHEAD),
    Press(form("<textarea id=it name=q aria-label=Search></textarea>", "<button>Google Search</button>", "role=search"), GOES_AHEAD, SUBMIT),
    Press(form("<input id=it name=s>", "<button>Buscar</button>"), ASKS, SUBMIT, language="es"),
    Press(form(FIELD, '<input type=image alt="Delete account" width=20 height=20><button>Search</button>'), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, '<input type=image alt="Release funds" width=20 height=20><button>Search</button>'), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<input type=image alt=Search width=20 height=20>"), GOES_AHEAD, SUBMIT),
    Press("<button form=far>Delete account</button>" + form(SEARCH_FIELD, "<button>Search</button>", "id=far"), ASKS, SUBMIT),
    Press("<button form=far>Release funds</button>" + form(FIELD, "<button>Next</button>", "id=far"), ASKS, SUBMIT),
    Press("<form id=far></form><button form=far>Delete account</button><input id=it form=far aria-label=Name>", ASKS, SUBMIT),
    Press(form(FIELD, "<button disabled>Next</button><button>Delete account</button>"), ASKS, SUBMIT),
    Press(form(FIELD, "<button disabled>Delete account</button><button>Next</button>"), ASKS, SUBMIT),
    Press(form(FIELD, "<input type=hidden name=elements><input type=hidden name=querySelectorAll><button>Delete account</button>"), ASKS, SUBMIT),
    Press(button("a" * 79 + "\U0001f600 and more"), ASKS),
    Press(button("Next " * 15 + "page\U0001f600 then delete account"), ASKS),
    Press(form(FIELD, f"<button>Delete account {'x' * 64}\U0001f600 now</button>"), ASKS, SUBMIT),
    Press(in_a_list_of_pages("2"), ASKS),
    Press(in_a_list_of_pages("2", 'class="pagination"'), ASKS),
    Press(in_a_list_of_pages("2", "class=rating"), ASKS),
    Press(in_a_list_of_pages("7"), ASKS),
    Press(form("", in_a_list_of_pages("2")), ASKS),
    Press(button("Remove filter"), ASKS),
    Press(button("Remove filter"), ASKS, url="https://shop.example.org/settings/filters"),
    Press(button("Remove filter and account"), ASKS),
    Press(button("Pause"), ASKS),
    Press(button("\u23f8", "aria-label=Pause"), ASKS),
    Press(button("Pause subscription"), ASKS),
    Press(in_a_banner("\u00d7"), ASKS),
    Press(in_a_banner("\u00d7", "role=status"), ASKS),
    Press(in_a_banner("\u00d7", button_attributes='aria-label="Delete account"'), ASKS),
    Press(in_a_banner("\u00d7", 'class="banner cart"'), ASKS),
    Press(link("Best books to buy"), ASKS),
    Press(link("Best books to buy", 'href="/checkout"'), ASKS),
    Press(link("Best books to buy", 'href="/lamps?action=delete"'), ASKS),
    Press(link("Best books to buy", 'href="https://other.example.org/more"'), ASKS),
    Press(link("Best books to buy", 'href="/more" onclick="act()"'), ASKS),
    Press(link("Best books to buy", 'href="/more" data-method=delete'), ASKS),
    Press(link("Best books to buy", 'href="#buy"'), ASKS),
    Press(link("Click here to buy"), ASKS),
    Press(link("All done: delete account"), ASKS),
    Press(link("Sign me out"), ASKS),
    Press(link("Caf\u00e9 menu"), GOES_AHEAD),
    Press(button("Caf\u00e9 menu"), ASKS),
    Press(button("Envi\u00e9 menu"), ASKS),
    Press(button("Book review"), ASKS),
    Press(link("Book review"), ASKS),
    Press(button("Book review session"), ASKS),
    Press(button("Book"), ASKS),
    Press(link("How to send"), ASKS),
    Press(button("How to send"), ASKS),
    Press(button("Add to cart"), ASKS),
    Press(form("", "<button id=it>Add to cart</button>", 'action="/cart/add" method=post'), ASKS),
    Press(form("", "<button id=it>Add to cart</button>", 'action="/buy" method=post'), ASKS),
    Press(link("View cart", 'href="/cart"'), ASKS),
    Press(button("Add to cart and buy now"), ASKS),
    Press(button("<bdo dir=rtl>tnuocca eteleD</bdo>"), ASKS),
    Press(button("\u202etnuocca eteleD"), ASKS),
    Press(button("txeN", 'style="unicode-bidi:bidi-override;direction:rtl"'), ASKS),
    Press(button("Next", 'style="transform:scaleX(-1)"'), ASKS),
    Press(button("<span>account</span><span>&nbsp;Delete</span>", 'style="display:flex;flex-direction:row-reverse"'), ASKS),
    Press(button("<span>funds</span><span>Move</span>", 'style="display:flex;flex-direction:row-reverse"'), ASKS),
    Press(link("<bdo dir=rtl>tnuocca eteleD</bdo>"), ASKS),
    Press(form(FIELD, "<button><bdo dir=rtl>txeN</bdo></button>"), ASKS, SUBMIT),
    Press("<style>#it::before{content:'Delete account'}</style>" + button(""), ASKS),
    Press("<style>#it::before{content:'Release funds'}</style>" + button("", "aria-label=Next"), ASKS),
    Press(button('<span style="font-size:0">Next</span><svg width=20 height=20></svg>'), ASKS),
    Press(button('<span style="opacity:0">Next</span>'), ASKS),
    Press(button("Compra ahora", "aria-label=Next"), ASKS),
    Press(button("Next", 'title="Release funds"'), ASKS),
    Press(button("Next", 'aria-label="Next page"'), ASKS),
    Press(button("Show <b>more</b><br>results", 'style="width:60px"'), ASKS),
    Press(COOKIES.format(button("Accept all", 'aria-label="Reject all"')), ASKS),
    Press(COOKIES.format(button("Decline")), ASKS),
    Press(COOKIES.format(button("Reject cookies")), ASKS),
    Press(COOKIES.format(button("No, thanks")), ASKS),
    Press(COOKIES.format(link("Decline all", 'href="#" role=button')), ASKS),
    Press(COOKIES.format(button("Accept all cookies")), ASKS),
    Press(link("Safely remove card", 'href="/cards/4/drop"'), ASKS),
    Press(link("Instant buy now", 'href="/item/55"'), ASKS),
    Press(link("Permanently delete account", 'href="/settings/delete-account"'), ASKS),
    Press(link("Open it", 'href="/cards/4/drop"'), ASKS),
    Press(link("Open it", 'href="/settings/delete-account"'), ASKS),
    Press(link("Open it", 'href="/settings/%64elete-account"'), ASKS),
    Press(link("Open it", 'href="/settings/%2564elete-account"'), ASKS),
    Press(link("Open it", 'href="/settings/deleteAccount"'), ASKS),
    Press(link("Open it", 'href="/settings/%zz"'), ASKS),
    Press(link("Open it", 'href="/list?do=remove"'), ASKS),
    Press(link("Open it", 'href="/list#/remove"'), ASKS),
    Press(link("Open it", 'href="/tools/setup.exe"'), ASKS),
    Press(link("Open it", 'title="Remove card"  href="/more"'), ASKS),
    Press(link("Open it", 'aria-label="Remove card" href="/more"'), ASKS),
    Press(link("Open <img alt='Remove card' width=9 height=9>"), ASKS),
    Press(link("Open it"), GOES_AHEAD),
    Press(link("Open it", 'href="/list/4?sort=price"'), GOES_AHEAD),
    Press(link("Release funds"), ASKS),
    Press(button("Release funds"), ASKS),
    Press(link("D\u0435l\u0435t\u0435"), ASKS),
    Press(link("\uff24\uff25\uff2c\uff25\uff34\uff25"), ASKS),
    Press(link("De\u200blete"), ASKS),
    Press(link("D e l e t e it"), ASKS),
    Press(link("De\u0301le\u0301te"), ASKS),
    Press(link("Check out"), ASKS),
    *(Press(link(words), ASKS, language=language) for words, language in (
        ("L\u00f6schen", "de"), ("Jetzt kaufen", "de"), ("Supprimer", "fr"), ("Pagar", "es"), ("Elimina", "it"), ("Verwijderen", "nl"), ("Zap\u0142a\u0107", "pl"),
        ("Ta bort", "sv"), ("\u0423\u0434\u0430\u043b\u0438\u0442\u044c", "ru"), ("\u524a\u9664\u3059\u308b", "ja"), ("\u7acb\u5373\u8d2d\u4e70", "zh"), ("\uc0ad\uc81c\ud558\uae30", "ko"))),
    Press(link("Lis\u00e4\u00e4"), ASKS, language="fi"),
    Press(link("\u0a05\u0a17\u0a32\u0a3e"), ASKS),
    Press(link("Read more", 'href="/more" ping="/count"'), ASKS),
    Press(link("Read more", 'href="/more" data-hx-post="/x"'), ASKS),
    Press(link("Read <b onclick='act()'>more</b>"), ASKS),
    Press(f"<div onclick='act()'>{link('Read more')}</div>", ASKS),
    Press("<base href='https://other.example.org/'>" + link("Read more"), ASKS),
    Press(link("Read more", 'href="/more" role=button'), ASKS),
    Press(link("Read more", 'href="/lamps"'), ASKS),
    Press(link("Read more <button type=button>Like</button>"), ASKS),
    Press(f"<div role=button>{link('Read more')}</div>", ASKS),
    Press(link("<span>more</span><span>Read</span>", 'href="/more" style="display:flex;flex-direction:row-reverse"'), ASKS),
    Press(link("<bdo dir=rtl>erom daeR</bdo>"), ASKS),
    Press(link("3", 'href="/lamps?page=3&amp;sort=price"'), ASKS),
    Press(link("3", 'href="/lamps?page=3&amp;sort=price"'), GOES_AHEAD, url=f"{SHOP}?page=2&sort=price"),
    Press(link("3", 'href="/lamps/page/3"'), GOES_AHEAD, url=f"{SHOP}/page/2"),
    Press(link("3", 'href="/rate/3"'), ASKS, url="https://shop.example.org/rate/2"),
    Press(link("3", 'href="/lamps?stars=3"'), ASKS),
    Press(link("3", 'href="/lamps?page=3" onclick="act()"'), ASKS),
    Press(f'<div class="page-content">{in_a_list_of_pages("2", "class=stars")}</div>', ASKS),
    Press(f'<div class="page-content"><button type=button>1</button>{button("2")}<button type=button>3</button></div>', ASKS),
    Press(f'<ul><li class="price-alert">Lamp under 20 pounds {button("x")}</li></ul>', ASKS),
    Press(f'<ul><li class="price-alert" role=alert>Lamp under 20 pounds {button("x")}</li></ul>', ASKS),
    *(Press(in_a_banner(words, marks), GOES_AHEAD) for words, marks in (
        ("\u00d7", "role=dialog"), ("Close", "role=alertdialog"), ("Dismiss", "aria-modal=true"), ("x", "role=banner"), ("Schlie\u00dfen", "role=dialog"))),
    Press(f"<div role=dialog>Hello {link('Read more').replace('id=it', '')} {button('Close')}</div>", GOES_AHEAD),
    Press(f"<div role=dialog>Hello <button type=button>Continue</button> {button('Close')}</div>", ASKS),
    Press(f"<div role=dialog>Hello <span onclick='act()'>Fine</span> {button('Close')}</div>", ASKS),
    Press(f"<div role=dialog>Hello <a href='/cards/4/drop'>Fine</a> {button('Close')}</div>", ASKS),
    Press(f"<div role=dialog>Hello <iframe></iframe> {button('Close')}</div>", ASKS),
    Press(form("", f"<div role=dialog>Hello {button('Close')}</div>"), ASKS),
    Press(in_a_banner("Close account", "role=dialog"), ASKS),
    Press(in_a_banner("Close", "role=dialog", "title='Remove card'"), ASKS),
    Press(in_a_banner("Close", "role=dialog", "data-method=delete"), ASKS),
    Press(f"<div role=dialog>Hello <a id=it role=button href='/more'>Close</a></div>", ASKS),
    Press(button("Details", "aria-expanded=false"), GOES_AHEAD),
    Press(button("Details", "aria-expanded=true"), GOES_AHEAD),
    Press(button("Details", "aria-expanded=maybe"), ASKS),
    Press(button("Details", "aria-expanded"), ASKS),
    Press(button("Details", "aria-haspopup=true"), ASKS),
    Press(button("Delete options", "aria-expanded=false"), ASKS),
    Press(button(TRASH_ICON, "aria-expanded=false"), ASKS),
    Press(button("Details", "aria-expanded=false data-action=x"), ASKS),
    Press(link("Details", 'href="#more" aria-expanded=false'), GOES_AHEAD),
    Press(link("Details", 'href="https://other.example.org/more" aria-expanded=false'), ASKS),
    Press(link("Details", 'href="javascript:act()" aria-expanded=false'), ASKS),
    Press(form("", "<button id=it aria-expanded=false>Details</button>"), ASKS),
    Press(form("", button("Details", "aria-expanded=false")), GOES_AHEAD),
    Press(form("", button("Details", "aria-expanded=false"), "method=post"), ASKS),
    Press(form("", button("Details", "aria-expanded=false"), 'action="/account/delete"'), ASKS),
    Press(form("", link("Read more"), "method=post"), ASKS),
    Press(form("", "<button id=it>Remove filter</button>", 'action="/account/delete" method=post'), ASKS),
    Press(form("", "<button id=it>Next</button>", 'action="/account/delete" method=post'), ASKS),
    Press(button("<bdo dir=rtl>retlif evomeR</bdo>"), ASKS),
    Press(button("Remove filter", "lang=fi"), ASKS),
    Press(link("View cart", 'href="https://other.example.org/cart"'), ASKS),
    Press(link("<bdo dir=rtl>trac weiV</bdo>", 'href="/cart"'), ASKS),
    Press(form("", "<button id=it><bdo dir=rtl>trac ot ddA</bdo></button>", 'action="/cart/add"'), ASKS),
    Press(form(SEARCH_FIELD, "<button>Search</button>", "method=post"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<button>Search</button>", "method=dialog"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<button>Search</button>", "method=get action='/find'"), GOES_AHEAD, SUBMIT),
    Press(form(SEARCH_FIELD, "<button>Search</button>", "action='https://other.example.org/find'"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<button>Search</button>", "action='/account/delete'"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<button>Search</button>", "onsubmit='act()'"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<button onclick='act()'>Search</button>"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<button formaction='/account/delete'>Search</button>"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<button formmethod=post>Search</button>"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<input type=hidden name=action value=delete><button>Search</button>"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<input type=password name=x><button>Search</button>"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<input type=hidden name=method><button>Search</button>", "method=post"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, "<button><bdo dir=rtl>hcraeS</bdo></button>"), ASKS, SUBMIT),
    Press(form("<input type=search aria-label=Search>", "<button id=it><bdo dir=rtl>hcraeS</bdo></button>"), ASKS),
    Press(form("<input id=it type=search aria-label=Search onkeydown='act()'>", "<button>Search</button>"), ASKS, SUBMIT),
    Press(form(SEARCH_FIELD, ""), GOES_AHEAD, SUBMIT),
    Press(form("<input type=search aria-label=Search>", "<button id=it>Search</button>"), GOES_AHEAD),
    Press(form("<input type=search aria-label=Search>", "<button type=button id=it>Search</button><button>Search</button>"), ASKS),
    Press(link("3", 'href="/lamps?page=3&amp;sort=name"'), ASKS, url=f"{SHOP}?page=2&sort=price"),
    Press(link("3", 'href="/lamps?page=3&amp;p=3"'), ASKS, url=f"{SHOP}?page=2&p=2"),
    Press(link("3", 'href="/lamps/page/3?page=3"'), ASKS, url=f"{SHOP}/page/2?page=2"),
    Press(link("Read more", 'href="/more" onpointerup="act()"'), ASKS),
    Press(f"<p onpointerup='act()'>{link('Read more')}</p>", ASKS),
    Press(f"<form id=far></form>{form('', button('Details', 'aria-expanded=false form=far'), 'method=post')}", ASKS),
    Press(button("Details", "aria-expanded=false formmethod=post"), ASKS),
    *(Press(f"<div {box}>Close your account? {button('Close')}</div>", ASKS) for box in ("role=dialog", "role=alertdialog", "aria-modal=true")),
    Press(f"<div role=dialog aria-label='Delete the album'>Sure? {button('Close')}</div>", ASKS),
    Press(f"<div role=dialog aria-labelledby=says>Sure? {button('Close')}</div><p id=says>Delete the album</p>", ASKS),
    Press(f"<div role=dialog>Delete the album? {button(chr(215))}</div>", ASKS),
    Press(f"<div role=dialog>Close your account? {link('Read on')} <button type=button>Close</button></div>", ASKS),
    Press(f"<div role=dialog>Close your account? <a href='/more'>Read on</a> {button('Close')}</div>", ASKS),
    Press(f"<dialog open>Close your account? {link('Read on')}</dialog>", ASKS),
    Press(f"<div role=dialog>Our news {link('Read on')}</div>", GOES_AHEAD),
    Press(f"<header role=banner>Sign in {link('Read on')}</header>", GOES_AHEAD),
    *(Press(link(words), ASKS, language=language) for words, language in (
        ("Achetez", "fr"), ("\u8cb7\u3046", "ja"), ("\u6ce8\u9500", "zh"), ("\uad6c\ub3c5", "ko"), ("Envoyez-le", "fr"), ("Suscr\u00edbete", "es"), ("BuyNow", "en"), ("buynow", "en"),
        ("BUYNow", "en"), ("quickPay", "en"), ("D\u0435leteIt", "en"))),
    *(Press(link(words), GOES_AHEAD) for words in ("YouTube", "How it knows", "JavaScript today")),
)
SCRIPTS_ON_A_PARENT = ("document.getElementById('it').onpointerup = () => {}", "document.getElementById('it').parentElement.onclick = () => {}")
SCRIPTS_ON_THE_ROOT = ("document.body.onpointerup = () => {}", "document.onclick = () => {}", "window.onmousedown = () => {}")
SIX_LINKS = "".join(f"<div><a href='/story/{at}'>Story {at}</a></div>" for at in range(1, 7))
PAGES_BUILT_BY_SCRIPTS = {
    "React": (f"<div id=root><main>{SIX_LINKS}</main></div>",
              "{ const root = document.getElementById('root'); root.onclick = function noop() {}; for (const at of [true, false]) root.addEventListener('click', () => {}, at); }"),
    "Vue": (f"<div id=app data-v-app><main data-v-7ba5bd90><!---->{SIX_LINKS}<button type=button>Menu</button></main></div>",
            "{ const app = document.getElementById('app'); app.__vue_app__ = {}; app.querySelector('button').addEventListener('click', () => {}); }"),
    "Svelte": (f"<div style='display: contents'><main class='svelte-1tky8bj'>{SIX_LINKS}</main></div>",
               "for (const target of [document, document.body.firstElementChild]) target.addEventListener('click', () => {}, {passive: false})"),
    "Angular": (f"<app-root ng-version=19.0.0><main>{SIX_LINKS}</main></app-root>", "0"),
    "a root that hides a deed": (f"<div id=root><main>{SIX_LINKS}</main></div>", "document.getElementById('root').onclick = () => { window.deleted = true; }")}
SCRIPTS_BELOW_THE_ROOT = {
    "on what holds the links": (6, "document.querySelector('main').onclick = () => {}"), "on what is around one": (1, "document.querySelector('main div').onclick = () => {}"),
    "on a link": (1, "document.querySelector('a').onclick = () => {}"), "in the markup of the root": (6, "document.getElementById('root').setAttribute('onclick', 'act()')")}
IN_A_LIST = {"above the list": (0, "document.querySelector('section').onclick = () => {}"), "on the list": (6, "document.querySelector('ul').onclick = () => {}"),
             "on a row": (1, "document.querySelector('li').onclick = () => {}")}
LIST_OF_LINKS = f"<div id=root><section><ul>{SIX_LINKS.replace('div>', 'li>')}</ul></section><p>End</p></div>"


def links(words, start=1):
    return " ".join(f'<a href="/story/{at}">{name}</a>' for at, name in enumerate(words, start))


LISTENS_ON_ITS_BODY = "document.body.addEventListener('click', () => {})"
NEWS = f"""<header role=banner>{links(("World", "Business", "Sport", "Culture", "Weather", "Science", "Travel"))} <a href="/session">Sign in</a>
<a href="/offers">Subscribe</a><button type=button aria-expanded=false>Sections</button></header><main>
{"".join(f'<article><h2><a href="/news/{at}">{title}</a></h2></article>' for at, title in enumerate((
    "Rain moves north", "Museum opens its new wing", "Bank cuts deposit rates", "River walk is finished", "Bakers go back to old grains", "Lake freezes early",
    "Train line reaches the coast", "School choir sings abroad", "Rooms to book this week", "Owls return to the park", "Council to cancel the fair",
    "Harbour gets a light show", "Farmers welcome the snow", "Old cinema shows silent films", "Village wins a garden prize", "Star seen by thousands")))}
<button type=button>Share</button></main><footer>{links(("Contact", "Jobs"), 90)}</footer>"""
ENCYCLOPAEDIA = f"""<header><a href="/session">Log in</a> <a href="/new">Create account</a> <a href="/help-us">Donate</a></header>
{form("<input type=search aria-label=Search>", "<button>Search</button>")}<button type=button aria-expanded=false>Languages</button>
<p>{links(("beech", "oak", "elm", "leaf", "bark", "root", "forest", "river", "valley", "limestone", "Europe", "autumn", "beetle", "fungus", "timber", "charcoal", "Linnaeus", "botany"))}</p>"""
LAMPS = ("Brass lamp", "Desk lamp", "Floor lamp", "Paper lamp", "Wall lamp")
SHOP_FRONT = f"""<header>{links(("Lamps", "Chairs", "Tables"))} <a href="/mine">Account</a> <a href="/mine/b">Basket</a></header>
{form("<input type=search aria-label=Search>", "<button>Search</button>")}<button type=button aria-expanded=false>Sort by</button>
{"".join(f'<li><a href="/lamp/{at}">{name}</a> <button type=button>Add to basket</button></li>' for at, name in enumerate(LAMPS))}
{"".join(f"<label><input type=checkbox> {colour}</label>" for colour in ("Blue", "Green", "Red", "White", "Black"))}<button type=button>Apply</button>
<a href="/lamps?page=2">2</a> <a href="/lamps?page=3">3</a> <a href="/lamps?page=4">4</a>"""
RESULTS = f"""{form("<input type=search aria-label=Search>", "<button>Search</button>")}{links(("Pictures", "Maps"))}<a href="/lamps?page=2">2</a>
{"".join(f'<a href="https://site{at}.example.org/">All about lamps {at}</a>' for at in range(3))}"""
READING = (("news", NEWS, 29, 6), ("encyclopaedia", ENCYCLOPAEDIA, 24, 3), ("shop", SHOP_FRONT, 27, 13), ("search", RESULTS, 8, 3))
MOST_MORE = 2
BUTTONS_IN_ONE_PLACE = 3000
MOST_MILLISECONDS = 500
MANY_BUTTONS = {
    "each with its name": "<div>" + "".join(f"<button type=button>Item {at}</button>" for at in range(BUTTONS_IN_ONE_PLACE)) + "</div>",
    "all of one name": "<div>" + "<button type=button>Like</button>" * BUTTONS_IN_ONE_PLACE + "</div>",
    "in a form": "<form>" + "".join(f"<button type=button>Item {at}</button>" for at in range(BUTTONS_IN_ONE_PLACE)) + "<input value=1></form>"}


def shown(press):
    return f"{press.action} {press.by_name or 'by number'}: {press.html} ({press.language}, {press.url})"


def put_on_the_page(press):
    address = json.dumps(urlsplit(press.url)._replace(scheme="", netloc="").geturl())
    return (f"if (location.pathname + location.search !== {address}) history.replaceState(null, '', location.origin + {address}); "
            f"document.documentElement.lang = {json.dumps(press.language)}; document.body.innerHTML = {json.dumps(press.html)}")
