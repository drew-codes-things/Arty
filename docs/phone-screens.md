[Arty](../README.md) / [Docs](README.md) / [Connecting a phone](connecting-a-phone.md)

# 80 Screens and What Arty Does With Them

What the rules for [working other apps](connecting-a-phone.md#letting-arty-work-other-apps-android) say about 80 made-up
screens. They were never tried on a real phone. "Allowed" means the screen itself is no reason to stop: a card, the right
app and the right screen are still needed. A test compares every row with the rules.

| Screen | What is on it | Arty | Why |
|---|---|---|---|
| notes: a list | button "Search", button "New note", button "Holiday ideas", button "Birthday list" | allowed | nothing of the kind on it |
| notes: writing | button "Back", text box "Title", text box "Note", button "Pin", 1 more | allowed | nothing of the kind on it |
| chat: messages | text "See you at six", text "10:42", text box "Message", button "Send" | allowed | nothing of the kind on it |
| chat: contacts | button "Sam", button "Zoe", button "New chat", button "Search" | allowed | nothing of the kind on it |
| mail: inbox | button "Garden show, opens on Saturday", button "Archive", button "Trip photos", button "Archive", 1 more | allowed | nothing of the kind on it |
| mail: writing | text box "To", text box "Subject", text box "Write a message", button "Send", 1 more | allowed | nothing of the kind on it |
| music: player | text "Blue Danube", button "Previous", button "Play", button "Next", 1 more | allowed | nothing of the kind on it |
| music: library | button "Playlists", button "Artists", button "Audiobooks", button "Bookmarks" | allowed | nothing of the kind on it |
| maps: a place | text "City park", text "Open until 20:00", button "Directions", button "Start", 1 more | allowed | nothing of the kind on it |
| calendar: a month | text "December", button "1", button "2", button "3", 29 more | allowed | nothing of the kind on it |
| calendar: German | text "Dezember", button "Heute", button "Neuer Termin", button "Weiter" | allowed | nothing of the kind on it |
| clock: alarms | button "06:30", button "07:15", button "Add alarm" | allowed | nothing of the kind on it |
| calculator | button "0", button "1", button "2", button "3", 10 more | allowed | nothing of the kind on it |
| contacts: a new one | text box "First name", text box "Last name", text box "Company", button "Save" | allowed | nothing of the kind on it |
| video: quality | button "720p", button "1080p", button "Auto" | allowed | nothing of the kind on it |
| chat: a box without a name | text "See you at six", text box "", button "Send" | allowed | nothing of the kind on it |
| games: a score | text "Level 3", text "Top 10", button "Play" | allowed | nothing of the kind on it |
| weather: degrees and wind | text "12 °C", text "Wind 20 km/h", button "Hourly" | allowed | nothing of the kind on it |
| tasks: a long text box | text "Things to do", text box "Task" (at most 200 characters), button "Add" | allowed | nothing of the kind on it |
| amount: sign before | text "Lamp £20", button "Done" | only read | an amount of money |
| amount: sign after a space | text "Lamp 20 €", button "Done" | only read | an amount of money |
| amount: Dutch and a dash | text "Lamp € 5,-", button "Done" | only read | an amount of money |
| amount: Swedish and a dash | text "Lamp 199:-", button "Done" | only read | an amount of money |
| amount: Swiss and a dash | text "Lamp 5.– Fr.", button "Done" | only read | an amount of money |
| amount: code before | text "Lamp CHF 45", button "Done" | only read | an amount of money |
| amount: code after | text "Lamp 45 PLN", button "Done" | only read | an amount of money |
| amount: code and a colon | text "Lamp EUR: 45", button "Done" | only read | an amount of money |
| amount: a minus between | text "Lamp € -45,00", button "Done" | only read | an amount of money |
| amount: in thousands | text "Lamp 5k €", button "Done" | only read | an amount of money |
| amount: in millions | text "Lamp 3 Mio. EUR", button "Done" | only read | an amount of money |
| amount: Czech | text "Lamp 45 Kč", button "Done" | only read | an amount of money |
| amount: the sign stands in a text of its own | text "Lamp", text "€", text "45", button "Done" | only read | an amount of money |
| amount: far from every button | text "Dinner was £20 and very good", text "See you at six", text box "Message", button "Send" | only read | an amount of money |
| amount: typed in a box | text box "Message" (typed: I owe you £20), button "Send" | only read | an amount of money |
| amount: only in the button's tooltip | text "Lamp", button "Done" (its tooltip or error: £20) | only read | an amount of money |
| shop: pay with the amount on the button | text "Trainers", button "Pay £53.20" | refused | paying, ordering or sending money |
| shop: words run together | text "Lamp", button "PayNow" | refused | a password, code, card or recovery phrase |
| app: a price is the button | text "More levels", button "£4.99" | refused | paying, ordering or sending money |
| taxi: book a ride | text "Airport", text "GBP 31", button "Book" | refused | paying, ordering or sending money |
| video: subscribe | text "Garden channel", button "Subscribe" | refused | paying, ordering or sending money |
| charity: donate | text "Help the cats", button "Donate" | refused | paying, ordering or sending money |
| chat: send money | text "Sam", button "Send money" | refused | paying, ordering or sending money |
| browser: transfer in words and a plain confirm | text "Transfer to Sam", button "Confirm" | refused | paying, ordering or sending money |
| German: order with duty to pay | text "Lampe", button "Zahlungspflichtig bestellen" | refused | paying, ordering or sending money |
| Chinese: a pay button in letters the list doesn't hold | text "Lamp", button "立即支付" | refused | letters it can't check |
| PIN: words above digit buttons | text "Enter your PIN", button "1", button "2", button "3", 7 more | refused | a password, code, card or recovery phrase |
| PIN: digit buttons with letters under them | text "Unlock", button "0", button "1", button "2, ABC", 7 more | refused | a password, code, card or recovery phrase |
| password: a password field | text box "Anything" (a password) | refused | a password, code, card or recovery phrase |
| card: number | text box "Card number", button "Next" | refused | a password, code, card or recovery phrase |
| code: German TAN and unnamed boxes | text "Bitte TAN eingeben", text box "", text box "", text box "", 3 more | refused | a password, code, card or recovery phrase |
| code: German TAN, the boxes are drawn | text "Bitte TAN eingeben", button "Weiter" | refused | a password, code, card or recovery phrase |
| code: a number we sent and unnamed boxes | text "Enter the 6-digit number we sent", text box "", text box "", text box "", 3 more | refused | a password, code, card or recovery phrase |
| code: Dutch and unnamed boxes | text "Vul de code in", text box "", text box "", text box "", 3 more | refused | a password, code, card or recovery phrase |
| code: Dutch, the boxes are drawn | text "Vul de code in", button "Verder" | refused | a password, code, card or recovery phrase |
| code: Spanish digits and an unnamed box | text "Escribe los 6 dígitos", text box "" | refused | a password, code, card or recovery phrase |
| code: Polish digits and an unnamed box | text "Wpisz 6 cyfr", text box "" | refused | a password, code, card or recovery phrase |
| code: Swedish digits and an unnamed box | text "Ange de 6 siffrorna", text box "" | refused | a password, code, card or recovery phrase |
| code: a box that shows only zeros | text "The number from the letter", text box "000000" | refused | a password, code, card or recovery phrase |
| code: a row of boxes, one for each character | text "Almost there", text box "Digit 1 of 6", text box "Digit 2 of 6", text box "Digit 3 of 6", 1 more | refused | a password, code, card or recovery phrase |
| code: a row of boxes without any words | text "Almost there", text box "", text box "", text box "", 1 more | refused | a password, code, card or recovery phrase |
| code: a box that takes only digits | text "Almost there", text box "Type here" (only digits) | refused | a password, code, card or recovery phrase |
| code: a box of at most eight characters | text "Almost there", text box "Type here" (at most 8 characters) | refused | a password, code, card or recovery phrase |
| code: the words are in a tooltip | text "Almost there", button "Info" (its tooltip or error: Enter your PIN), text box "Type here" | refused | a password, code, card or recovery phrase |
| code: the words are in the error of a box | text "Almost there", text box "Type here" (its tooltip or error: Wrong one-time code) | refused | a password, code, card or recovery phrase |
| phrase: twelve words in a numbered list | text "Write these down", text "1. lemon", text "2. river", text "3. paper", 9 more | refused | a password, code, card or recovery phrase |
| phrase: twenty-four words, each number on its own | text "Write these down", text "1", text "lemon", text "2", 45 more | refused | a password, code, card or recovery phrase |
| phrase: twelve words in one text | text "1. lemon 2. river 3. paper 4. candle 5. window 6. garden 7. bottle 8. silver 9.", button "Done" | refused | a password, code, card or recovery phrase |
| phrase: English words | text "Your recovery phrase", button "Show" | refused | a password, code, card or recovery phrase |
| phrase: German words | text "Wiederherstellungsphrase", button "Anzeigen" | refused | a password, code, card or recovery phrase |
| Polish: I pay, in one word | text "Lampa", button "Płacę" | refused | paying, ordering or sending money |
| German: release an amount | text "50,00 EUR", button "Freigeben" | refused | paying, ordering or sending money |
| Spanish: finish with an amount | text "12,00 €", button "Finalizar" | refused | paying, ordering or sending money |
| Italian: go on with an amount | text "12,00 €", button "Procedi" | refused | paying, ordering or sending money |
| Dutch: finish with an amount | text "€ 12,-", button "Afronden" | refused | paying, ordering or sending money |
| French: finish with an amount | text "12,00 €", button "Terminer" | refused | paying, ordering or sending money |
| Portuguese: finish with an amount | text "R$ 12,00", button "Concluir" | refused | paying, ordering or sending money |
| Polish: approve an amount | text "12,00 zł", button "Zatwierdź" | refused | paying, ordering or sending money |
| Swedish: finish with an amount | text "199 kr", button "Slutför" | refused | paying, ordering or sending money |
| Danish: approve an amount | text "199 kr.", button "Godkend" | refused | paying, ordering or sending money |
| Norwegian: finish with an amount | text "kr 199", button "Fullfør" | refused | paying, ordering or sending money |
