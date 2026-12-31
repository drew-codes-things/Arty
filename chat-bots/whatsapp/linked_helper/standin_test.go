package main

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"io"
	"sync"
	"testing"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/types"
	"go.mau.fi/whatsmeow/types/events"
)

const (
	owner    = "4915550000001"
	stranger = "4915550007777"
	patience = 5 * time.Second
)

type standIn struct {
	lock        sync.Mutex
	handlers    []whatsmeow.EventHandlerWithSuccessStatus
	done        []string
	connect     func(attempt int) error
	attempts    int
	isOffline   bool
	hasLink     bool
	linkedTo    string
	phones      map[string]string
	sent        []*waE2E.Message
	sentTo      []types.JID
	sendError   error
	pairError   error
	logoutError error
	fetched     []byte
	fetchError  error
	fetchPanics bool
}

func (s *standIn) note(what string) {
	s.lock.Lock()
	defer s.lock.Unlock()
	s.done = append(s.done, what)
}

func (s *standIn) noted() []string {
	s.lock.Lock()
	defer s.lock.Unlock()
	return append([]string(nil), s.done...)
}

func (s *standIn) tell(event any) bool {
	s.lock.Lock()
	handlers := append([]whatsmeow.EventHandlerWithSuccessStatus(nil), s.handlers...)
	s.lock.Unlock()
	for _, handle := range handlers {
		if !handle(event) {
			return false
		}
	}
	return true
}

func (s *standIn) AddEventHandlerWithSuccessStatus(handle whatsmeow.EventHandlerWithSuccessStatus) uint32 {
	s.lock.Lock()
	defer s.lock.Unlock()
	s.handlers = append(s.handlers, handle)
	return uint32(len(s.handlers))
}

func (s *standIn) Connect() error {
	s.note("connect")
	s.attempts++
	if s.connect == nil {
		return nil
	}
	return s.connect(s.attempts)
}

func (s *standIn) Disconnect() { s.note("disconnect") }

func (s *standIn) WaitForConnection(time.Duration) bool { return !s.isOffline }

func (s *standIn) GenerateMessageID() types.MessageID { return "SENT1" }

func (s *standIn) SendMessage(_ context.Context, to types.JID, message *waE2E.Message, _ ...whatsmeow.SendRequestExtra) (whatsmeow.SendResponse, error) {
	s.lock.Lock()
	defer s.lock.Unlock()
	s.sent, s.sentTo = append(s.sent, message), append(s.sentTo, to)
	return whatsmeow.SendResponse{}, s.sendError
}

func (s *standIn) Upload(_ context.Context, data []byte, media whatsmeow.MediaType) (whatsmeow.UploadResponse, error) {
	s.note("upload " + string(media))
	return whatsmeow.UploadResponse{DirectPath: "/kept", FileLength: uint64(len(data))}, nil
}

func (s *standIn) DownloadMediaWithPath(_ context.Context, path string, _, _, _ []byte, _ int, _ whatsmeow.MediaType, _ string) ([]byte, error) {
	s.note("fetch " + path)
	if s.fetchPanics {
		panic("crypto/cipher: input not full blocks")
	}
	return s.fetched, s.fetchError
}

func (s *standIn) MarkRead(_ context.Context, ids []types.MessageID, _ time.Time, chat, _ types.JID, _ ...types.ReceiptType) error {
	s.note("read " + ids[0] + " in " + chat.String())
	return nil
}

func (s *standIn) PairPhone(_ context.Context, phone string, _ bool, _ whatsmeow.PairClientType, _ string) (string, error) {
	s.note("pair " + phone)
	return "ABCD-1234", s.pairError
}

func (s *standIn) Logout(context.Context) error {
	s.note("logout")
	return s.logoutError
}

func (s *standIn) isLinked() bool { return s.hasLink }

func (s *standIn) linkedNumber() string { return s.linkedTo }

func (s *standIn) keepOnlyTheLink() { s.note("keep only the link") }

func (s *standIn) phoneOf(_ context.Context, hidden types.JID) types.JID {
	if phone := s.phones[hidden.User]; phone != "" {
		return types.NewJID(phone, types.DefaultUserServer)
	}
	return types.EmptyJID
}

type said struct {
	report
	data []byte
}

type listener struct {
	t    *testing.T
	told chan said
}

func listen(t *testing.T) (*reporter, *listener) {
	from, to := io.Pipe()
	heard := &listener{t, make(chan said, 2000)}
	go func() {
		for {
			lengths := make([]byte, frameLengthBytes)
			if _, err := io.ReadFull(from, lengths); err != nil {
				return
			}
			header := make([]byte, binary.BigEndian.Uint32(lengths))
			data := make([]byte, binary.BigEndian.Uint32(lengths[4:]))
			_, _ = io.ReadFull(from, header)
			_, _ = io.ReadFull(from, data)
			var told report
			_ = json.Unmarshal(header, &told)
			heard.told <- said{told, data}
		}
	}()
	t.Cleanup(func() { _ = from.Close() })
	return &reporter{to: to}, heard
}

func (l *listener) next(kind string) said {
	l.t.Helper()
	select {
	case told := <-l.told:
		if told.Say != kind {
			l.t.Fatalf("heard %q and not %q: %+v", told.Say, kind, told.report)
		}
		return told
	case <-time.After(patience):
		l.t.Fatalf("never heard %q", kind)
	}
	return said{}
}

func (l *listener) hearsNothing() {
	l.t.Helper()
	select {
	case told := <-l.told:
		l.t.Fatalf("heard %+v", told.report)
	case <-time.After(30 * time.Millisecond):
	}
}

func framed(t *testing.T, asked command) []byte {
	t.Helper()
	header, err := json.Marshal(asked)
	if err != nil {
		t.Fatal(err)
	}
	var written bytes.Buffer
	if err := (&reporter{to: &written}).write(header, asked.data); err != nil {
		t.Fatal(err)
	}
	return written.Bytes()
}

func soon(t *testing.T, what string, isSo func() bool) {
	t.Helper()
	for ends := time.Now().Add(patience); time.Now().Before(ends); time.Sleep(time.Millisecond) {
		if isSo() {
			return
		}
	}
	t.Fatalf("never happened: %s", what)
}

func result[T any](t *testing.T, from <-chan T) T {
	t.Helper()
	select {
	case found := <-from:
		return found
	case <-time.After(patience):
		t.Fatal("it never ended")
	}
	panic("unreachable")
}

func phone(number string) types.JID { return types.NewJID(number, types.DefaultUserServer) }

func messageFrom(sender types.JID, content *waE2E.Message) *events.Message {
	info := types.MessageInfo{MessageSource: types.MessageSource{Chat: sender, Sender: sender}, ID: "M1", Timestamp: time.Unix(1800000000, 0)}
	return (&events.Message{Info: info, RawMessage: content}).UnwrapRaw()
}
