package main

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"reflect"
	"strings"
	"testing"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	"google.golang.org/protobuf/proto"
)

func running(t *testing.T, client *standIn) (*service, *listener, io.WriteCloser, <-chan string) {
	out, heard := listen(t)
	made := newService(client, out)
	from, to := io.Pipe()
	ended := make(chan string, 1)
	ctx, stop := untilStopped()
	go func() { ended <- made.run(ctx, stop, from) }()
	t.Cleanup(func() { _ = to.Close() })
	soon(t, "a connection", func() bool { return len(client.noted()) > 0 })
	client.tell(&events.Connected{})
	heard.next("connected")
	return made, heard, to, ended
}

func ask(t *testing.T, to io.Writer, asked command) {
	t.Helper()
	if _, err := to.Write(framed(t, asked)); err != nil {
		t.Fatal(err)
	}
}

func TestAMessageCountsAsReceivedOnlyOnceTheBotTookIt(t *testing.T) {
	client := &standIn{}
	_, heard, to, _ := running(t, client)
	isReceived := make(chan bool, 1)
	go func() { isReceived <- client.tell(messageFrom(phone(owner), text("hi"))) }()
	told := heard.next("message")
	select {
	case <-isReceived:
		t.Fatal("it counted before the bot took it")
	case <-time.After(30 * time.Millisecond):
	}
	ask(t, to, command{Do: "taken", Number: told.Number + 1})
	ask(t, to, command{Do: "taken", Number: told.Number})
	if !result(t, isReceived) || told.Message.Text != "hi" || told.Message.Sender != owner {
		t.Errorf("%+v", told.Message)
	}
}

func TestAMessageTheBotNeverTookComesAgain(t *testing.T) {
	client := &standIn{}
	_, heard, to, ended := running(t, client)
	isReceived := make(chan bool, 1)
	go func() { isReceived <- client.tell(messageFrom(phone(owner), text("hi"))) }()
	heard.next("message")
	_ = to.Close()
	if result(t, isReceived) || result(t, ended) != "" {
		t.Error("a message was confirmed though the bot had gone")
	}
	if done := client.noted(); done[len(done)-1] != "disconnect" {
		t.Errorf("it ended without leaving: %v", done)
	}
}

type fullPipe struct{}

func (fullPipe) Write([]byte) (int, error) { return 0, io.ErrClosedPipe }

func TestAMessageThatNeverReachedTheBotComesAgain(t *testing.T) {
	made := newService(&standIn{}, &reporter{to: fullPipe{}})
	if made.receive(context.Background(), messageFrom(phone(owner), text("hi"))) {
		t.Error("a message was confirmed though it couldn't be written")
	}
}

func TestItEndsWithTheBotAlsoWhileConnecting(t *testing.T) {
	out, _ := listen(t)
	ctx, stop := untilStopped()
	client := &standIn{connect: func(int) error {
		<-ctx.Done()
		return ctx.Err()
	}}
	ended := make(chan string, 1)
	go func() { ended <- newService(client, out).run(ctx, stop, strings.NewReader("")) }()
	if why := result(t, ended); why != "" {
		t.Errorf("it ended with %q", why)
	}
}

func TestTheSenderIsTheRealNumberOrNobody(t *testing.T) {
	client := &standIn{phones: map[string]string{"777": stranger}}
	made := newService(client, nil)
	hidden := func(user string) types.JID { return types.JID{User: user, Server: types.HiddenUserServer, Device: 4} }
	cases := map[string]struct {
		known  []types.JID
		number string
	}{
		"a number":                  {[]types.JID{phone(owner)}, owner},
		"hidden, number beside it":  {[]types.JID{hidden("1"), phone(owner)}, owner},
		"hidden, looked up":         {[]types.JID{hidden("777"), types.EmptyJID}, stranger},
		"hidden, unknown":           {[]types.JID{hidden("888"), types.EmptyJID}, ""},
		"hidden, like the owner's":  {[]types.JID{hidden(owner)}, ""},
		"another service's address": {[]types.JID{types.NewJID(owner, types.MessengerServer)}, ""},
	}
	for name, wanted := range cases {
		if number := made.numberOf(context.Background(), wanted.known...); number != wanted.number {
			t.Errorf("%s: %q", name, number)
		}
	}
}

func TestAMessageWithoutANumberIsToldWithNothingOfIt(t *testing.T) {
	client := &standIn{}
	_, heard, _, _ := running(t, client)
	hidden := types.NewJID("888", types.HiddenUserServer)
	reaction := &waE2E.Message{ReactionMessage: &waE2E.ReactionMessage{Text: proto.String("x")}}
	if !client.tell(messageFrom(hidden, reaction)) {
		t.Error("a reaction would come again")
	}
	heard.hearsNothing()
	if !client.tell(messageFrom(hidden, text("private words"))) {
		t.Error("it would come again")
	}
	if told := heard.next("no_number"); !reflect.DeepEqual(told.report, report{Say: "no_number"}) || len(told.data) != 0 {
		t.Errorf("%+v", told.report)
	}
	heard.hearsNothing()
}

func TestDeliveredIsToldOnlyForAMessageSentToThatPerson(t *testing.T) {
	out, heard := listen(t)
	made := newService(&standIn{phones: map[string]string{"777": owner}}, out)
	made.sent.remember("A", owner)
	receipt := func(from types.JID, kind types.ReceiptType, id string) *events.Receipt {
		return &events.Receipt{MessageSource: types.MessageSource{Sender: from, Chat: from}, Type: kind, MessageIDs: []string{id}, Timestamp: time.Unix(50, 0)}
	}
	ourOwn, inAGroup := receipt(phone(owner), "", "A"), receipt(phone(owner), "", "A")
	ourOwn.IsFromMe, inAGroup.IsGroup = true, true
	for _, silent := range []*events.Receipt{receipt(phone(stranger), "", "A"), receipt(phone(owner), "", "B"), ourOwn, inAGroup,
		receipt(phone(owner), types.ReceiptTypeSender, "A"), receipt(phone(owner), types.ReceiptTypeRetry, "A"), receipt(phone(owner), types.ReceiptTypeInactive, "A")} {
		made.noteShown(context.Background(), silent)
	}
	heard.hearsNothing()
	for _, kind := range []types.ReceiptType{types.ReceiptTypeDelivered, types.ReceiptTypeRead} {
		made.noteShown(context.Background(), receipt(types.NewJID("777", types.HiddenUserServer), kind, "A"))
		if told := heard.next("shown"); told.ID != "A" || told.At != 50 {
			t.Errorf("%+v", told.report)
		}
	}
	for number := range mostSentKept {
		made.sent.remember(fmt.Sprint(number), owner)
	}
	if made.sent.isTo("A", owner) || len(made.sent.to) != mostSentKept || !made.sent.isTo("0", owner) {
		t.Error("more than the newest sent messages are kept")
	}
}

func TestTextIsSentWithItsId(t *testing.T) {
	client := &standIn{}
	_, heard, to, _ := running(t, client)
	longest := strings.Repeat("ü", mostSentTextChars)
	ask(t, to, command{Do: "text", Call: 5, To: owner, Text: longest})
	if told := heard.next("answer"); told.Call != 5 || told.ID != "SENT1" || told.Why != "" {
		t.Errorf("%+v", told.report)
	}
	if client.sent[0].GetConversation() != longest || client.sentTo[0] != phone(owner) {
		t.Errorf("sent to %v", client.sentTo[0])
	}
	for _, wrong := range []command{{Do: "text", To: owner, Text: longest + "u"}, {Do: "text", To: owner}, {Do: "text", To: "1@g.us", Text: "x"},
		{Do: "file", To: owner}, {Do: "file", To: "status@broadcast", data: []byte("x")}, {Do: "join"}, {}, {Do: "fetch", File: "x"},
		{Do: "read", Chat: "1@g.us", Message: "M"}, {Do: "read", Chat: phone(owner).String()}} {
		ask(t, to, wrong)
		if told := heard.next("answer"); told.Why == "" || told.IsRefused {
			t.Errorf("%+v was answered with %+v", wrong, told.report)
		}
	}
	if len(client.sent) != 1 {
		t.Errorf("%d messages were sent", len(client.sent))
	}
}

func TestAPictureGoesAsAPictureAndTheRestAsAFile(t *testing.T) {
	client := &standIn{}
	_, heard, to, _ := running(t, client)
	ask(t, to, command{Do: "file", To: owner, Name: "a.png", Mime: "image/png", data: []byte("abc")})
	heard.next("answer")
	ask(t, to, command{Do: "file", To: owner, Name: "a.svg", Mime: "image/svg+xml", data: []byte("abc")})
	heard.next("answer")
	if client.sent[0].GetImageMessage().GetFileLength() != 3 || client.sent[1].GetDocumentMessage().GetFileName() != "a.svg" {
		t.Errorf("%v", client.sent)
	}
	ask(t, to, command{Do: "read", Chat: phone(owner).String(), Message: "M1"})
	heard.next("answer")
	if done := client.noted(); done[len(done)-1] != "read M1 in "+phone(owner).String() {
		t.Errorf("%v", done)
	}
}

func TestAFileOverTheLimitIsNeverFetched(t *testing.T) {
	client := &standIn{fetched: []byte("data")}
	_, heard, to, _ := running(t, client)
	big := storedFile{whatsmeow.MediaImage, "/v/1", hash, hash, hash, mostFileBytes + 1}
	ask(t, to, command{Do: "fetch", File: big.token()})
	if told := heard.next("answer"); told.Why != errTooBig.Error() {
		t.Errorf("%+v", told.report)
	}
	big.Size = mostFileBytes
	ask(t, to, command{Do: "fetch", File: big.token()})
	if told := heard.next("answer"); told.Why != "" || !bytes.Equal(told.data, client.fetched) {
		t.Errorf("%+v", told.report)
	}
	client.fetched = make([]byte, mostFileBytes+1)
	ask(t, to, command{Do: "fetch", File: big.token()})
	if told := heard.next("answer"); told.Why != errTooBig.Error() || len(told.data) != 0 {
		t.Errorf("%+v", told.report)
	}
}

func TestAFileThatBreaksTheLibraryEndsOnlyItsOwnCall(t *testing.T) {
	client := &standIn{fetchPanics: true}
	_, heard, to, _ := running(t, client)
	ask(t, to, command{Do: "fetch", Call: 3, File: storedFile{whatsmeow.MediaImage, "/v/1", hash, hash, hash, 5}.token()})
	if told := heard.next("answer"); told.Call != 3 || told.Why != errBroken.Error() || told.IsRefused {
		t.Errorf("%+v", told.report)
	}
	ask(t, to, command{Do: "text", To: owner, Text: "still there"})
	if told := heard.next("answer"); told.ID != "SENT1" {
		t.Errorf("%+v", told.report)
	}
}

func TestWhyWhatsAppSaidNo(t *testing.T) {
	refused := func(code int) error { return fmt.Errorf("%w %d", whatsmeow.ErrServerReturnedError, code) }
	cases := []struct {
		err       error
		reason    string
		isRefused bool
	}{
		{refused(479), "code 479", true}, {refused(400), "code 400", true}, {refused(463), "code 463", false}, {refused(429), "code 429", false},
		{refused(500), "code 500", false}, {whatsmeow.ErrServerReturnedError, "code 0", false},
		{whatsmeow.ErrNotConnected, "isn't connected", false}, {whatsmeow.ErrMessageTimedOut, "too long", false},
		{context.DeadlineExceeded, "too long", false}, {whatsmeow.ErrMediaDownloadFailedWith404, "any more", false},
		{fmt.Errorf("failed: %w", errTooBig), "too big", false},
	}
	for _, wanted := range cases {
		if !strings.Contains(reasonOf(wanted.err), wanted.reason) || isAboutTheMessage(wanted.err) != wanted.isRefused {
			t.Errorf("%v: %q, refused %v", wanted.err, reasonOf(wanted.err), isAboutTheMessage(wanted.err))
		}
	}
	if told := reasonOf(errors.New("https://mmg.whatsapp.net/v/secret of " + owner)); strings.Contains(told, "secret") || strings.Contains(told, owner) {
		t.Errorf("the reason holds private values: %q", told)
	}
}

func TestNothingIsSentWhileOffline(t *testing.T) {
	client := &standIn{isOffline: true}
	_, heard, to, _ := running(t, client)
	ask(t, to, command{Do: "text", To: owner, Text: "hi"})
	if told := heard.next("answer"); told.Why != errNotConnected.Error() || len(client.sent) != 0 {
		t.Errorf("%+v", told.report)
	}
}

func TestWhatTheBotSaysHasToFit(t *testing.T) {
	for name, wrong := range map[string][]byte{
		"a huge header": {0xff, 0xff, 0xff, 0xff, 0, 0, 0, 0}, "huge data": {0, 0, 0, 2, 0xff, 0xff, 0xff, 0xff},
		"no JSON": {0, 0, 0, 1, 0, 0, 0, 0, 'x'}, "half a frame": {0, 0, 0, 9, 0, 0, 0, 0, '{'}} {
		client := &standIn{}
		_, _, to, ended := running(t, client)
		_, _ = to.Write(wrong)
		if name == "half a frame" {
			_ = to.Close()
		}
		if why := result(t, ended); why != "" {
			t.Errorf("%s ended it with %q", name, why)
		}
	}
	told := report{Say: "answer", data: make([]byte, mostFileBytes+1)}
	if err := (&reporter{to: io.Discard}).say(told); !errors.Is(err, errBadFrame) {
		t.Error("a frame over the limit was written")
	}
}

func TestTheLongestMessageFitsInAFrame(t *testing.T) {
	stuffed := &waE2E.Message{ExtendedTextMessage: &waE2E.ExtendedTextMessage{Text: stringOf("\x01", mostTextChars)}}
	found, _ := incomingFrom(messageFrom(phone(owner), stuffed), owner)
	if err := (&reporter{to: io.Discard}).say(report{Say: "message", Message: &found}); err != nil || !found.IsReadable {
		t.Errorf("%v", err)
	}
}

func stringOf(letter string, count int) *string {
	made := strings.Repeat(letter, count)
	return &made
}
