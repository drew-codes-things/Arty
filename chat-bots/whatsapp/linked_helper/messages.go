package main

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"regexp"
	"strings"
	"unicode/utf8"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	"google.golang.org/protobuf/reflect/protoreflect"
)

const (
	mostTextChars = 65536
	mostNameChars = 200
	mostIDChars   = 200
	hashBytes     = 32
)

var (
	phoneNumber    = regexp.MustCompile(`^[0-9]{6,20}$`)
	errUnknownFile = errors.New("that file can't be fetched")

	sideFields   = namesOf("messageContextInfo", "senderKeyDistributionMessage")
	silentFields = namesOf("protocolMessage", "reactionMessage", "encReactionMessage", "pollUpdateMessage", "keepInChatMessage",
		"pinInChatMessage", "editedMessage", "secretEncryptedMessage", "call", "callLogMesssage", "stickerSyncRmrMessage", "placeholderMessage")
	ownContextFields = namesOf("stanzaID", "participant", "quotedMessage", "quotedType", "mentionedJID", "isForwarded", "forwardingScore",
		"expiration", "ephemeralSettingTimestamp", "ephemeralSharedSecret", "disappearingMode")

	fileKinds = map[string]fileKind{
		"imageMessage":    {"image", whatsmeow.MediaImage},
		"stickerMessage":  {"sticker", whatsmeow.MediaImage},
		"videoMessage":    {"video", whatsmeow.MediaVideo},
		"ptvMessage":      {"video", whatsmeow.MediaVideo},
		"audioMessage":    {"audio", whatsmeow.MediaAudio},
		"documentMessage": {"document", whatsmeow.MediaDocument},
	}
)

type fileKind struct {
	name  string
	media whatsmeow.MediaType
}

type incoming struct {
	ID           string `json:"id"`
	Chat         string `json:"chat"`
	Sender       string `json:"sender"`
	SentAt       int64  `json:"sent_at"`
	Text         string `json:"text,omitempty"`
	RepliesTo    string `json:"replies_to,omitempty"`
	FileKind     string `json:"file_kind,omitempty"`
	File         string `json:"file,omitempty"`
	FileName     string `json:"file_name,omitempty"`
	Mime         string `json:"mime,omitempty"`
	IsRecorded   bool   `json:"is_recorded"`
	IsPassedOn   bool   `json:"is_passed_on"`
	IsReadable   bool   `json:"is_readable"`
	IsVouchedFor bool   `json:"is_vouched_for"`
}

type storedFile struct {
	Media     whatsmeow.MediaType `json:"media"`
	Path      string              `json:"path"`
	Key       []byte              `json:"key"`
	Sum       []byte              `json:"sum"`
	SealedSum []byte              `json:"sealed_sum"`
	Size      uint64              `json:"size"`
}

type sentFile interface {
	whatsmeow.DownloadableMessage
	GetFileLength() uint64
	GetMimetype() string
}

func namesOf(names ...string) map[string]bool {
	found := make(map[string]bool, len(names))
	for _, name := range names {
		found[name] = true
	}
	return found
}

func isFromSomeoneInASingleChat(event *events.Message) bool {
	info := event.Info
	isSingleChat := info.Chat.Server == types.DefaultUserServer || info.Chat.Server == types.HiddenUserServer
	isSentHere := !info.IsFromMe && info.DeviceSentMeta == nil && event.SourceWebMsg == nil
	return isSingleChat && isSentHere && !info.IsGroup && !info.Sender.IsBot() && !event.IsEdit && info.Edit == ""
}

func filledFields(message protoreflect.Message) []string {
	var names []string
	message.Range(func(field protoreflect.FieldDescriptor, _ protoreflect.Value) bool {
		names = append(names, string(field.Name()))
		return true
	})
	return names
}

func contentFields(message *waE2E.Message) (names []string, isSaidWithMore bool) {
	for _, name := range filledFields(message.ProtoReflect()) {
		if silentFields[name] {
			isSaidWithMore = true
		} else if !sideFields[name] {
			names = append(names, name)
		}
	}
	return names, isSaidWithMore
}

func incomingFrom(event *events.Message, sender string) (incoming, bool) {
	found := incoming{ID: event.Info.ID, Chat: event.Info.Chat.ToNonAD().String(), Sender: sender, SentAt: event.Info.Timestamp.Unix()}
	if event.Message == nil || found.ID == "" || len(found.ID) > mostIDChars || !phoneNumber.MatchString(sender) {
		return incoming{}, false
	}
	kinds, isSaidWithMore := contentFields(event.Message)
	if len(kinds) == 0 {
		return incoming{}, false
	}
	if len(kinds) > 1 || event.IsViewOnce {
		return found, true
	}
	context := found.fill(kinds[0], event.Message)
	if utf8.RuneCountInString(found.Text) > mostTextChars {
		return incoming{ID: found.ID, Chat: found.Chat, Sender: found.Sender, SentAt: found.SentAt}, true
	}
	found.RepliesTo = shortened(context.GetStanzaID(), mostIDChars)
	found.IsPassedOn = context.GetIsForwarded() || context.GetForwardingScore() > 0
	found.IsReadable = strings.TrimSpace(found.Text) != "" || found.File != ""
	found.IsVouchedFor = found.IsReadable && !isSaidWithMore && !event.IsBotInvoke && isOnlyKnown(event.Message, context)
	return found, true
}

func isOnlyKnown(message *waE2E.Message, context *waE2E.ContextInfo) bool {
	if len(message.ProtoReflect().GetUnknown()) > 0 || message.GetMessageContextInfo().GetBotMetadata() != nil {
		return false
	}
	if context == nil {
		return true
	}
	for _, name := range filledFields(context.ProtoReflect()) {
		if !ownContextFields[name] {
			return false
		}
	}
	return len(context.ProtoReflect().GetUnknown()) == 0
}

func (found *incoming) fill(kind string, message *waE2E.Message) *waE2E.ContextInfo {
	switch kind {
	case "conversation":
		found.Text = message.GetConversation()
	case "extendedTextMessage":
		found.Text = message.GetExtendedTextMessage().GetText()
		return message.GetExtendedTextMessage().GetContextInfo()
	case "imageMessage":
		picture := message.GetImageMessage()
		found.Text = picture.GetCaption()
		found.attach(kind, picture, picture.GetViewOnce())
		return picture.GetContextInfo()
	case "stickerMessage":
		found.attach(kind, message.GetStickerMessage(), false)
		return message.GetStickerMessage().GetContextInfo()
	case "videoMessage", "ptvMessage":
		video := message.GetVideoMessage()
		if kind == "ptvMessage" {
			video = message.GetPtvMessage()
		}
		found.Text = video.GetCaption()
		found.attach(kind, video, video.GetViewOnce())
		return video.GetContextInfo()
	case "audioMessage":
		audio := message.GetAudioMessage()
		found.attach(kind, audio, audio.GetViewOnce())
		found.IsRecorded = found.File != "" && audio.GetPTT()
		return audio.GetContextInfo()
	case "documentMessage":
		document := message.GetDocumentMessage()
		found.Text = document.GetCaption()
		found.FileName = shortened(document.GetFileName(), mostNameChars)
		found.attach(kind, document, false)
		return document.GetContextInfo()
	}
	return nil
}

func (found *incoming) attach(kind string, file sentFile, isViewOnce bool) {
	stored := storedFile{fileKinds[kind].media, file.GetDirectPath(), file.GetMediaKey(), file.GetFileSHA256(), file.GetFileEncSHA256(), file.GetFileLength()}
	if isViewOnce || !stored.isWhole() {
		found.Text = ""
		return
	}
	found.FileKind, found.File, found.Mime = fileKinds[kind].name, stored.token(), shortened(file.GetMimetype(), mostNameChars)
}

func (stored storedFile) isWhole() bool {
	isSealed := len(stored.Key) == hashBytes && len(stored.Sum) == hashBytes && len(stored.SealedSum) == hashBytes
	return isSealed && strings.HasPrefix(stored.Path, "/") && len(stored.Path) <= mostHeaderBytes/16
}

func (stored storedFile) token() string {
	written, err := json.Marshal(stored)
	if err != nil {
		return ""
	}
	return base64.RawURLEncoding.EncodeToString(written)
}

func fileFrom(token string) (storedFile, error) {
	var stored storedFile
	written, err := base64.RawURLEncoding.DecodeString(token)
	if err != nil || json.Unmarshal(written, &stored) != nil || !stored.isWhole() {
		return storedFile{}, errUnknownFile
	}
	return stored, nil
}

func shortened(text string, mostChars int) string {
	letters := []rune(text)
	if len(letters) <= mostChars {
		return text
	}
	return string(letters[len(letters)-mostChars:])
}
