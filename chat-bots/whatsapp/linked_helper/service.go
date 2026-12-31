package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
	"google.golang.org/protobuf/proto"
)

const (
	mostSentTextChars = 4096
	mostCallsAtOnce   = 4
	mostSentKept      = 1000
	reconnectingTime  = 20 * time.Second
	answerTime        = 30 * time.Second
	sendTime          = 60 * time.Second
	fileTime          = 5 * time.Minute
)

var (
	errNotConnected = errors.New("WhatsApp isn't connected just now")
	errBroken       = errors.New("that file or message couldn't be handled")
	errBadCall      = errors.New("the bot asked for something that can't be sent")
	pictureMimes    = namesOf("image/jpeg", "image/png")

	notAboutTheMessage = map[int]bool{401: true, 403: true, 408: true, 429: true, 463: true}
)

type sentMessages struct {
	lock  sync.Mutex
	to    map[types.MessageID]string
	order []types.MessageID
}

func (s *sentMessages) remember(id types.MessageID, to string) {
	s.lock.Lock()
	defer s.lock.Unlock()
	s.to[id] = to
	s.order = append(s.order, id)
	if len(s.order) > mostSentKept {
		delete(s.to, s.order[0])
		s.order = s.order[1:]
	}
}

func (s *sentMessages) isTo(id types.MessageID, person string) bool {
	s.lock.Lock()
	defer s.lock.Unlock()
	to, isKnown := s.to[id]
	return isKnown && to == person
}

type service struct {
	*connection
	sent       sentMessages
	lock       sync.Mutex
	last       uint64
	waiting    map[uint64]chan struct{}
	freePlaces chan struct{}
}

func newService(to client, out *reporter) *service {
	return &service{connection: newConnection(to, out), sent: sentMessages{to: map[types.MessageID]string{}},
		waiting: map[uint64]chan struct{}{}, freePlaces: make(chan struct{}, mostCallsAtOnce)}
}

func (s *service) run(ctx context.Context, stop context.CancelFunc, commands io.Reader) string {
	defer stop()
	s.client.AddEventHandlerWithSuccessStatus(func(event any) bool { return s.handle(ctx, event) })
	go func() {
		defer stop()
		s.follow(ctx, commands)
	}()
	return s.stay(ctx)
}

func (s *service) handle(ctx context.Context, event any) bool {
	switch told := event.(type) {
	case *events.Message:
		return s.receive(ctx, told)
	case *events.Receipt:
		s.noteShown(ctx, told)
	default:
		s.note(event)
	}
	return true
}

func (s *service) receive(ctx context.Context, event *events.Message) bool {
	if !isFromSomeoneInASingleChat(event) {
		return true
	}
	number := s.numberOf(ctx, event.Info.Sender, event.Info.SenderAlt)
	if kinds, _ := contentFields(event.Message); number == "" && len(kinds) > 0 {
		_ = s.out.say(report{Say: "no_number"})
	}
	message, isWanted := incomingFrom(event, number)
	return !isWanted || s.handOver(ctx, message)
}

func (s *service) numberOf(ctx context.Context, known ...types.JID) string {
	for _, person := range known {
		if person.Server == types.DefaultUserServer {
			return person.User
		}
	}
	for _, person := range known {
		if person.Server != types.HiddenUserServer {
			continue
		}
		if phone := s.client.phoneOf(ctx, person.ToNonAD()); phone.Server == types.DefaultUserServer {
			return phone.User
		}
	}
	return ""
}

func (s *service) handOver(ctx context.Context, message incoming) bool {
	isTaken := make(chan struct{})
	s.lock.Lock()
	s.last++
	number := s.last
	s.waiting[number] = isTaken
	s.lock.Unlock()
	defer s.forget(number)
	if err := s.out.say(report{Say: "message", Number: number, Message: &message}); err != nil {
		return errors.Is(err, errBadFrame)
	}
	select {
	case <-isTaken:
		return true
	case <-ctx.Done():
		return false
	}
}

func (s *service) forget(number uint64) {
	s.lock.Lock()
	defer s.lock.Unlock()
	delete(s.waiting, number)
}

func (s *service) noteTaken(number uint64) {
	s.lock.Lock()
	defer s.lock.Unlock()
	if isTaken, isWaiting := s.waiting[number]; isWaiting {
		close(isTaken)
		delete(s.waiting, number)
	}
}

func (s *service) noteShown(ctx context.Context, receipt *events.Receipt) {
	isShown := receipt.Type == types.ReceiptTypeDelivered || receipt.Type == types.ReceiptTypeRead || receipt.Type == types.ReceiptTypePlayed
	if !isShown || receipt.IsFromMe || receipt.IsGroup {
		return
	}
	person := s.numberOf(ctx, receipt.Sender, receipt.SenderAlt)
	for _, id := range receipt.MessageIDs {
		if s.sent.isTo(id, person) && s.out.say(report{Say: "shown", ID: id, At: receipt.Timestamp.Unix()}) != nil {
			return
		}
	}
}

func (s *service) follow(ctx context.Context, commands io.Reader) {
	for {
		asked, err := readCommand(commands)
		if err != nil {
			return
		}
		if asked.Do == "taken" {
			s.noteTaken(asked.Number)
			continue
		}
		select {
		case s.freePlaces <- struct{}{}:
		case <-ctx.Done():
			return
		}
		go func() {
			defer func() { <-s.freePlaces }()
			s.answer(ctx, asked)
		}()
	}
}

func (s *service) answer(ctx context.Context, asked command) {
	told, err := s.doUnbroken(ctx, asked)
	if err != nil {
		told = report{Why: reasonOf(err), IsRefused: isAboutTheMessage(err)}
	}
	told.Say, told.Call = "answer", asked.Call
	if errors.Is(s.out.say(told), errBadFrame) {
		_ = s.out.say(report{Say: "answer", Call: asked.Call, Why: errTooBig.Error()})
	}
}

func (s *service) doUnbroken(ctx context.Context, asked command) (told report, err error) {
	defer func() {
		if recover() != nil {
			told, err = report{}, errBroken
		}
	}()
	return s.do(ctx, asked)
}

func (s *service) do(ctx context.Context, asked command) (report, error) {
	if !s.client.WaitForConnection(reconnectingTime) {
		return report{}, errNotConnected
	}
	switch asked.Do {
	case "text":
		return s.sendText(ctx, asked)
	case "file":
		return s.sendFile(ctx, asked)
	case "fetch":
		return s.fetch(ctx, asked)
	case "read":
		return report{}, s.markRead(ctx, asked)
	}
	return report{}, errBadCall
}

func (s *service) sendText(ctx context.Context, asked command) (report, error) {
	if strings.TrimSpace(asked.Text) == "" || utf8.RuneCountInString(asked.Text) > mostSentTextChars {
		return report{}, errBadCall
	}
	return s.send(ctx, asked.To, &waE2E.Message{Conversation: proto.String(asked.Text)})
}

func (s *service) send(ctx context.Context, to string, message *waE2E.Message) (report, error) {
	if !phoneNumber.MatchString(to) {
		return report{}, errBadCall
	}
	ctx, stop := context.WithTimeout(ctx, sendTime)
	defer stop()
	id := s.client.GenerateMessageID()
	s.sent.remember(id, to)
	_, err := s.client.SendMessage(ctx, types.NewJID(to, types.DefaultUserServer), message, whatsmeow.SendRequestExtra{ID: id, Timeout: answerTime})
	return report{ID: id}, err
}

func (s *service) sendFile(ctx context.Context, asked command) (report, error) {
	if !phoneNumber.MatchString(asked.To) || len(asked.data) == 0 {
		return report{}, errBadCall
	}
	media := whatsmeow.MediaDocument
	if pictureMimes[asked.Mime] {
		media = whatsmeow.MediaImage
	}
	uploading, stop := context.WithTimeout(ctx, fileTime)
	defer stop()
	stored, err := s.client.Upload(uploading, asked.data, media)
	if err != nil {
		return report{}, err
	}
	return s.send(ctx, asked.To, fileMessage(media, stored, asked))
}

func fileMessage(media whatsmeow.MediaType, stored whatsmeow.UploadResponse, asked command) *waE2E.Message {
	if media == whatsmeow.MediaImage {
		return &waE2E.Message{ImageMessage: &waE2E.ImageMessage{Mimetype: &asked.Mime, URL: &stored.URL, DirectPath: &stored.DirectPath,
			MediaKey: stored.MediaKey, FileEncSHA256: stored.FileEncSHA256, FileSHA256: stored.FileSHA256, FileLength: &stored.FileLength}}
	}
	return &waE2E.Message{DocumentMessage: &waE2E.DocumentMessage{Mimetype: &asked.Mime, FileName: &asked.Name, Title: &asked.Name,
		URL: &stored.URL, DirectPath: &stored.DirectPath, MediaKey: stored.MediaKey, FileEncSHA256: stored.FileEncSHA256,
		FileSHA256: stored.FileSHA256, FileLength: &stored.FileLength}}
}

func (s *service) fetch(ctx context.Context, asked command) (report, error) {
	stored, err := fileFrom(asked.File)
	if err != nil {
		return report{}, err
	}
	if stored.Size > mostFileBytes {
		return report{}, errTooBig
	}
	ctx, stop := context.WithTimeout(ctx, fileTime)
	defer stop()
	data, err := s.client.DownloadMediaWithPath(ctx, stored.Path, stored.SealedSum, stored.Sum, stored.Key, int(stored.Size), stored.Media, "")
	return report{data: data}, err
}

func (s *service) markRead(ctx context.Context, asked command) error {
	chat, err := types.ParseJID(asked.Chat)
	isSingleChat := chat.Server == types.DefaultUserServer || chat.Server == types.HiddenUserServer
	if err != nil || !isSingleChat || asked.Message == "" {
		return errBadCall
	}
	ctx, stop := context.WithTimeout(ctx, answerTime)
	defer stop()
	return s.client.MarkRead(ctx, []types.MessageID{asked.Message}, s.now(), chat, chat)
}

func refusalCode(err error) int {
	if !errors.Is(err, whatsmeow.ErrServerReturnedError) {
		return 0
	}
	words := strings.Fields(err.Error())
	code, notANumber := strconv.Atoi(words[len(words)-1])
	if notANumber != nil {
		return 0
	}
	return code
}

func isAboutTheMessage(err error) bool {
	code := refusalCode(err)
	return code >= 400 && code < 500 && !notAboutTheMessage[code]
}

func reasonOf(err error) string {
	for _, known := range []error{errNotConnected, errBroken, errBadCall, errTooBig, errUnknownFile} {
		if errors.Is(err, known) {
			return known.Error()
		}
	}
	switch {
	case errors.Is(err, whatsmeow.ErrServerReturnedError):
		return fmt.Sprintf("WhatsApp refused with code %d", refusalCode(err))
	case errors.Is(err, whatsmeow.ErrNotConnected):
		return errNotConnected.Error()
	case errors.Is(err, whatsmeow.ErrMessageTimedOut), errors.Is(err, context.DeadlineExceeded):
		return "WhatsApp took too long"
	case errors.Is(err, whatsmeow.ErrMediaDownloadFailedWith403), errors.Is(err, whatsmeow.ErrMediaDownloadFailedWith404), errors.Is(err, whatsmeow.ErrMediaDownloadFailedWith410):
		return "WhatsApp doesn't have that file any more"
	}
	return "WhatsApp didn't do it"
}
