package main

import (
	"bytes"
	"strings"
	"testing"

	"go.mau.fi/whatsmeow/proto/waAICommon"
	"go.mau.fi/whatsmeow/proto/waCommon"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/proto/waWeb"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	"google.golang.org/protobuf/encoding/protowire"
	"google.golang.org/protobuf/proto"
)

func text(words string) *waE2E.Message { return &waE2E.Message{Conversation: proto.String(words)} }

func textWith(context *waE2E.ContextInfo) *waE2E.Message {
	return &waE2E.Message{ExtendedTextMessage: &waE2E.ExtendedTextMessage{Text: proto.String("yes"), ContextInfo: context}}
}

var (
	hash    = bytes.Repeat([]byte{7}, hashBytes)
	picture = &waE2E.ImageMessage{DirectPath: proto.String("/v/1"), MediaKey: hash, FileSHA256: hash, FileEncSHA256: hash,
		FileLength: proto.Uint64(9), Mimetype: proto.String("image/jpeg"), Caption: proto.String("look")}
	unknownField = protowire.AppendVarint(protowire.AppendTag(nil, 9999, protowire.VarintType), 1)
)

func voiceNote(isRecorded bool) *waE2E.Message {
	return &waE2E.Message{AudioMessage: &waE2E.AudioMessage{DirectPath: proto.String("/v/2"), MediaKey: hash, FileSHA256: hash,
		FileEncSHA256: hash, PTT: proto.Bool(isRecorded), Mimetype: proto.String("audio/ogg; codecs=opus")}}
}

func TestOnlyMessagesOfSomeoneElseInASingleChatAreTaken(t *testing.T) {
	changes := map[string]func(*events.Message){
		"a group":           func(m *events.Message) { m.Info.IsGroup = true },
		"a group's address": func(m *events.Message) { m.Info.Chat = types.NewJID("1", types.GroupServer) },
		"a status post":     func(m *events.Message) { m.Info.Chat = types.StatusBroadcastJID },
		"a channel":         func(m *events.Message) { m.Info.Chat = types.NewJID("1", types.NewsletterServer) },
		"our own":           func(m *events.Message) { m.Info.IsFromMe = true },
		"our other device":  func(m *events.Message) { m.Info.DeviceSentMeta = &types.DeviceSentMeta{} },
		"an older chat":     func(m *events.Message) { m.SourceWebMsg = &waWeb.WebMessageInfo{} },
		"an edit":           func(m *events.Message) { m.IsEdit = true },
		"a marked edit":     func(m *events.Message) { m.Info.Edit = types.EditAttributeMessageEdit },
		"a company's bot":   func(m *events.Message) { m.Info.Sender = types.NewJID("1", types.BotServer) },
	}
	if !isFromSomeoneInASingleChat(messageFrom(phone(owner), text("hi"))) {
		t.Error("an ordinary message was left out")
	}
	for name, change := range changes {
		event := messageFrom(phone(owner), text("hi"))
		change(event)
		if isFromSomeoneInASingleChat(event) {
			t.Errorf("%s was taken", name)
		}
	}
}

func TestWhatIsNoMessageIsLeftOut(t *testing.T) {
	event := messageFrom(phone(owner), text("hi"))
	silent := map[string]*waE2E.Message{
		"nothing": nil, "empty": {},
		"a reaction":  {ReactionMessage: &waE2E.ReactionMessage{Text: proto.String("yes")}},
		"a deletion":  {ProtocolMessage: &waE2E.ProtocolMessage{Type: waE2E.ProtocolMessage_REVOKE.Enum()}},
		"a vote":      {PollUpdateMessage: &waE2E.PollUpdateMessage{}},
		"only a mark": {MessageContextInfo: &waE2E.MessageContextInfo{}},
	}
	for name, content := range silent {
		event.Message = content
		if _, isWanted := incomingFrom(event, owner); isWanted {
			t.Errorf("%s was handed over", name)
		}
	}
	event.Message = text("hi")
	for _, sender := range []string{"", "me", "12345", strings.Repeat("1", 21)} {
		if _, isWanted := incomingFrom(event, sender); isWanted {
			t.Errorf("a message from %q was handed over", sender)
		}
	}
	event.Info.ID = strings.Repeat("A", mostIDChars+1)
	if _, isWanted := incomingFrom(event, owner); isWanted {
		t.Error("a message with an endless id was handed over")
	}
}

func TestAMessageIsVouchedForOnlyWhenAllOfItIsKnown(t *testing.T) {
	strangeText, strangeContext := text("yes"), &waE2E.ContextInfo{}
	strangeText.ProtoReflect().SetUnknown(unknownField)
	strangeContext.ProtoReflect().SetUnknown(unknownField)
	cases := map[string]struct {
		content                 *waE2E.Message
		isVouched, isForwarding bool
	}{
		"plain":               {text("yes"), true, false},
		"a reply":             {textWith(&waE2E.ContextInfo{StanzaID: proto.String("SENT1"), QuotedMessage: text("old")}), true, false},
		"disappearing":        {textWith(&waE2E.ContextInfo{Expiration: proto.Uint32(9)}), true, false},
		"forwarded":           {textWith(&waE2E.ContextInfo{IsForwarded: proto.Bool(true)}), true, true},
		"often forwarded":     {textWith(&waE2E.ContextInfo{ForwardingScore: proto.Uint32(5)}), true, true},
		"from an advert":      {textWith(&waE2E.ContextInfo{ExternalAdReply: &waE2E.ContextInfo_ExternalAdReplyInfo{}}), false, false},
		"from a link":         {textWith(&waE2E.ContextInfo{EntryPointConversionSource: proto.String("click_to_chat_link")}), false, false},
		"an unknown mark":     {strangeText, false, false},
		"an unknown context":  {textWith(strangeContext), false, false},
		"through a bot":       {&waE2E.Message{Conversation: proto.String("yes"), MessageContextInfo: &waE2E.MessageContextInfo{BotMetadata: &waAICommon.BotMetadata{}}}, false, false},
		"with something more": {&waE2E.Message{Conversation: proto.String("yes"), ReactionMessage: &waE2E.ReactionMessage{}}, false, false},
	}
	for name, wanted := range cases {
		found, isWanted := incomingFrom(messageFrom(phone(owner), wanted.content), owner)
		if !isWanted || !found.IsReadable || found.IsVouchedFor != wanted.isVouched || found.IsPassedOn != wanted.isForwarding {
			t.Errorf("%s: %+v", name, found)
		}
	}
	reply, _ := incomingFrom(messageFrom(phone(owner), cases["a reply"].content), owner)
	if reply.RepliesTo != "SENT1" || reply.Text != "yes" || reply.Chat != owner+"@s.whatsapp.net" || reply.SentAt != 1800000000 {
		t.Errorf("a reply came as %+v", reply)
	}
}

func TestWhatCanNotBeReadIsToldWithoutItsWords(t *testing.T) {
	onceOnly := proto.Clone(picture).(*waE2E.ImageMessage)
	onceOnly.ViewOnce = proto.Bool(true)
	withoutKey := proto.Clone(picture).(*waE2E.ImageMessage)
	withoutKey.MediaKey = nil
	elsewhere := proto.Clone(picture).(*waE2E.ImageMessage)
	elsewhere.DirectPath, elsewhere.URL = proto.String("@evil.example/x"), proto.String("http://192.0.2.1/x")
	cases := map[string]*waE2E.Message{
		"a place":               {LocationMessage: &waE2E.LocationMessage{}},
		"a contact":             {ContactMessage: &waE2E.ContactMessage{DisplayName: proto.String("Someone")}},
		"two kinds at once":     {Conversation: proto.String("yes"), ImageMessage: picture},
		"endless words":         text(strings.Repeat("a", mostTextChars+1)),
		"a picture shown once":  {ImageMessage: onceOnly},
		"wrapped to show once":  {ViewOnceMessage: &waE2E.FutureProofMessage{Message: &waE2E.Message{ImageMessage: picture}}},
		"a file without a key":  {ImageMessage: withoutKey},
		"a file kept elsewhere": {ImageMessage: elsewhere},
		"blank":                 text(" \n"),
	}
	for name, content := range cases {
		found, isWanted := incomingFrom(messageFrom(phone(owner), content), owner)
		if !isWanted || found.IsReadable || found.IsVouchedFor || strings.TrimSpace(found.Text) != "" || found.File != "" {
			t.Errorf("%s: wanted %v, %+v", name, isWanted, found)
		}
	}
	longest, _ := incomingFrom(messageFrom(phone(owner), text(strings.Repeat("a", mostTextChars))), owner)
	if !longest.IsReadable {
		t.Error("the longest words allowed were refused")
	}
}

func TestAFileComesWithWhatIsNeededToFetchIt(t *testing.T) {
	found, _ := incomingFrom(messageFrom(phone(owner), &waE2E.Message{ImageMessage: picture}), owner)
	stored, err := fileFrom(found.File)
	if err != nil || stored.Path != "/v/1" || stored.Size != 9 || found.FileKind != "image" || found.Text != "look" || !found.IsVouchedFor {
		t.Errorf("%+v, %+v, %v", found, stored, err)
	}
	for _, isRecorded := range []bool{true, false} {
		sound, _ := incomingFrom(messageFrom(phone(owner), voiceNote(isRecorded)), owner)
		if sound.IsRecorded != isRecorded || sound.FileKind != "audio" {
			t.Errorf("a sound came as %+v", sound)
		}
	}
	for _, token := range []string{"", "x", "e30", "!!"} {
		if _, err := fileFrom(token); err == nil {
			t.Errorf("%q was taken for a file", token)
		}
	}
	named := &waE2E.DocumentMessage{DirectPath: proto.String("/v/3"), MediaKey: hash, FileSHA256: hash, FileEncSHA256: hash,
		FileName: proto.String(strings.Repeat("n", 5000) + ".pdf")}
	document, _ := incomingFrom(messageFrom(phone(owner), &waE2E.Message{DocumentMessage: named}), owner)
	if len(document.FileName) != mostNameChars || !strings.HasSuffix(document.FileName, ".pdf") {
		t.Errorf("the name came as %q", document.FileName)
	}
}

func TestADeletedOrEditedMessageNamesNoOtherMessage(t *testing.T) {
	edit := messageFrom(phone(owner), &waE2E.Message{EditedMessage: &waE2E.FutureProofMessage{Message: &waE2E.Message{
		ProtocolMessage: &waE2E.ProtocolMessage{Key: &waCommon.MessageKey{ID: proto.String("M0")}, EditedMessage: text("yes")}}}})
	if isFromSomeoneInASingleChat(edit) {
		t.Error("an edit was taken")
	}
}
