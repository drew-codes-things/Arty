package main

import (
	"context"
	"errors"
	"io"
	"net/http"
	"strings"
	"time"

	_ "github.com/mattn/go-sqlite3"
	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/proto/waE2E"
	"go.mau.fi/whatsmeow/store"
	"go.mau.fi/whatsmeow/store/sqlstore"
	"go.mau.fi/whatsmeow/types"
	"google.golang.org/protobuf/proto"
)

const (
	stateFile       = "state.db"
	stateAddress    = "file:" + stateFile + "?_foreign_keys=on&_busy_timeout=5000&_journal_mode=WAL"
	shownName       = "Arty"
	fileHosts       = ".whatsapp.net"
	sealingBytes    = 64
	mostSealedBytes = mostFileBytes + sealingBytes
)

var (
	errTooBig       = errors.New("that file is too big")
	errWrongAddress = errors.New("an address that isn't WhatsApp's own")
	errNotKept      = errors.New("contacts and chat settings aren't kept")
)

type client interface {
	AddEventHandlerWithSuccessStatus(whatsmeow.EventHandlerWithSuccessStatus) uint32
	Connect() error
	Disconnect()
	WaitForConnection(time.Duration) bool
	GenerateMessageID() types.MessageID
	SendMessage(context.Context, types.JID, *waE2E.Message, ...whatsmeow.SendRequestExtra) (whatsmeow.SendResponse, error)
	Upload(context.Context, []byte, whatsmeow.MediaType) (whatsmeow.UploadResponse, error)
	DownloadMediaWithPath(ctx context.Context, path string, sealedSum, sum, key []byte, size int, media whatsmeow.MediaType, kind string) ([]byte, error)
	MarkRead(ctx context.Context, ids []types.MessageID, at time.Time, chat, sender types.JID, kind ...types.ReceiptType) error
	PairPhone(context.Context, string, bool, whatsmeow.PairClientType, string) (string, error)
	Logout(context.Context) error
	isLinked() bool
	linkedNumber() string
	keepOnlyTheLink()
	phoneOf(context.Context, types.JID) types.JID
}

type account struct {
	*whatsmeow.Client
	container *sqlstore.Container
}

func openAccount(ctx context.Context) (*account, error) {
	container, err := sqlstore.New(ctx, "sqlite3", stateAddress, nil)
	if err != nil {
		return nil, err
	}
	device, err := container.GetFirstDevice(ctx)
	if err != nil {
		return nil, errors.Join(err, container.Close())
	}
	store.DeviceProps.Os = proto.String(shownName)
	opened := &account{whatsmeow.NewClient(device, nil), container}
	opened.BackgroundEventCtx = ctx
	opened.EnableAutoReconnect = false
	opened.DisableLoginAutoReconnect = true
	opened.SynchronousAck = true
	opened.EnableDecryptedEventBuffer = true
	opened.ManualHistorySyncDownload = true
	opened.SetMediaHTTPClient(guardedFileClient(http.DefaultTransport))
	opened.SetWebsocketHTTPClient(impatientClient())
	opened.SetPreLoginHTTPClient(impatientClient())
	opened.keepOnlyTheLink()
	return opened, nil
}

func impatientClient() *http.Client {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.ResponseHeaderTimeout = answerTime
	return &http.Client{Transport: transport}
}

func (a *account) isLinked() bool {
	return a.Store.ID != nil
}

func (a *account) linkedNumber() string {
	if !a.isLinked() {
		return ""
	}
	return a.Store.ID.User
}

func (a *account) keepOnlyTheLink() {
	if !a.Store.Initialized {
		return
	}
	a.Store.Contacts = &store.NoopStore{}
	a.Store.ChatSettings = &store.NoopStore{}
	a.Store.AppStateKeys = &store.NoopStore{Error: errNotKept}
	a.Store.AppState = &store.NoopStore{Error: errNotKept}
}

func (a *account) phoneOf(ctx context.Context, hidden types.JID) types.JID {
	phone, err := a.Store.LIDs.GetPNForLID(ctx, hidden)
	if err != nil {
		return types.EmptyJID
	}
	return phone
}

type guardedFiles struct {
	next http.RoundTripper
	most int64
}

func guardedFileClient(next http.RoundTripper) *http.Client {
	return &http.Client{Transport: guardedFiles{next, mostSealedBytes}, CheckRedirect: func(*http.Request, []*http.Request) error {
		return http.ErrUseLastResponse
	}}
}

func (g guardedFiles) RoundTrip(request *http.Request) (*http.Response, error) {
	address := request.URL
	isUsualPort := address.Port() == "" || address.Port() == "443"
	if address.Scheme != "https" || !isUsualPort || !strings.HasSuffix(address.Hostname(), fileHosts) {
		return nil, errWrongAddress
	}
	response, err := g.next.RoundTrip(request)
	if err != nil {
		return nil, err
	}
	bounded := &boundedBody{response.Body, g.most}
	if response.ContentLength > g.most {
		bounded.left = 0
	}
	response.Body = bounded
	return response, nil
}

type boundedBody struct {
	io.ReadCloser
	left int64
}

func (b *boundedBody) Read(into []byte) (int, error) {
	if int64(len(into)) > b.left+1 {
		into = into[:b.left+1]
	}
	count, err := b.ReadCloser.Read(into)
	if b.left -= int64(count); b.left < 0 {
		return 0, errTooBig
	}
	return count, err
}
