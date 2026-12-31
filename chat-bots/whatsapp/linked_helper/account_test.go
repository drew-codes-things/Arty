package main

import (
	"bytes"
	"context"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"testing"

	"go.mau.fi/whatsmeow/proto/waAdv"
	"go.mau.fi/whatsmeow/types"
)

type server func(*http.Request) (*http.Response, error)

func (s server) RoundTrip(request *http.Request) (*http.Response, error) { return s(request) }

func answering(status, size int, declared int64, headers http.Header) server {
	return func(*http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: status, ContentLength: declared, Header: headers, Body: io.NopCloser(bytes.NewReader(make([]byte, size)))}, nil
	}
}

func TestFilesAreFetchedOnlyFromWhatsAppsOwnAddresses(t *testing.T) {
	asked := 0
	files := guardedFileClient(server(func(request *http.Request) (*http.Response, error) {
		asked++
		return answering(200, 1, 1, nil)(request)
	}))
	for _, address := range []string{"http://mmg.whatsapp.net/x", "https://192.0.2.1/x", "https://mmg.whatsapp.net.evil.example/x", "https://mmg.whatsapp.net:8443/x",
		"https://evilwhatsapp.net/x", "https://mmg.whatsapp.net@evil.example/x"} {
		if _, err := files.Get(address); !errors.Is(err, errWrongAddress) {
			t.Errorf("%s: %v", address, err)
		}
	}
	if _, err := files.Get("https://mmg.whatsapp.net/x"); err != nil || asked != 1 {
		t.Errorf("%v after %d requests", err, asked)
	}
}

func TestARedirectIsNotFollowed(t *testing.T) {
	files := guardedFileClient(answering(302, 0, 0, http.Header{"Location": {"https://media.whatsapp.net/y"}}))
	if response, err := files.Get("https://mmg.whatsapp.net/x"); err != nil || response.StatusCode != 302 {
		t.Errorf("%v, %v", response, err)
	}
}

func TestAFileIsReadOnlyUpToTheLimit(t *testing.T) {
	for _, tried := range []struct {
		size     int
		declared int64
		isTaken  bool
	}{{mostSealedBytes, -1, true}, {mostSealedBytes + 1, -1, false}, {mostSealedBytes + 1, 5, false}, {10, mostSealedBytes + 1, false}, {10, 10, true}} {
		response, err := guardedFileClient(answering(200, tried.size, tried.declared, nil)).Get("https://mmg.whatsapp.net/x")
		if err != nil {
			t.Fatal(err)
		}
		data, err := io.ReadAll(response.Body)
		if tried.isTaken != (err == nil) || err != nil && !errors.Is(err, errTooBig) || err == nil && len(data) != tried.size {
			t.Errorf("%d bytes, %d declared: %d read, %v", tried.size, tried.declared, len(data), err)
		}
	}
}

func inside(t *testing.T) string {
	t.Helper()
	back, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	folder := filepath.Join(t.TempDir(), "linked")
	if err := enter(folder); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.Chdir(back) })
	return folder
}

func TestTheFolderAndEverythingInItIsTheUsersOwn(t *testing.T) {
	folder := inside(t)
	if err := os.Chmod(folder, 0o755); err != nil {
		t.Fatal(err)
	}
	client := &standIn{}
	out, heard := listen(t)
	if why := start(context.Background(), "run", folder, out); why != whyNotLinked || heard.next("hello").Version != helperVersion || len(client.done) != 0 {
		t.Errorf("it ended with %q", why)
	}
	for _, path := range []string{folder, filepath.Join(folder, stateFile), filepath.Join(folder, lockFile)} {
		found, err := os.Stat(path)
		if err != nil || found.Mode().Perm()&othersMayNot != 0 {
			t.Errorf("%s: %v, %v", path, found, err)
		}
	}
}

func TestAFolderThatIsALinkOrAFileIsRefused(t *testing.T) {
	place := t.TempDir()
	link, file := filepath.Join(place, "link"), filepath.Join(place, "file")
	if err := errors.Join(os.Symlink(t.TempDir(), link), os.WriteFile(file, nil, privateFile)); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{link, file, filepath.Join(place, "missing", "deeper")} {
		if enter(path) == nil {
			t.Errorf("%s was entered", path)
		}
	}
}

func someoneElsesFolder(t *testing.T) string {
	t.Helper()
	if os.Geteuid() != 0 {
		return "/"
	}
	folder := t.TempDir()
	if err := os.Chown(folder, 1, 1); err != nil {
		t.Fatal(err)
	}
	return folder
}

func TestAFolderOfSomeoneElseIsRefused(t *testing.T) {
	if err := enter(someoneElsesFolder(t)); !errors.Is(err, errNotPrivate) {
		t.Errorf("it was refused with %v", err)
	}
}

func TestALockThatIsALinkIsNotFollowed(t *testing.T) {
	inside(t)
	elsewhere := filepath.Join(t.TempDir(), "elsewhere")
	if err := os.Symlink(elsewhere, lockFile); err != nil {
		t.Fatal(err)
	}
	if lock, why := lockHere(); why != whyBadState {
		_ = lock.Close()
		t.Errorf("it ended with %q", why)
	}
	if _, err := os.Lstat(elsewhere); !errors.Is(err, os.ErrNotExist) {
		t.Errorf("the file behind the link was made: %v", err)
	}
}

func TestOnlyOneHelperRunsInAFolder(t *testing.T) {
	folder := inside(t)
	held, why := lockHere()
	if why != "" {
		t.Fatal(why)
	}
	out, heard := listen(t)
	if why := start(context.Background(), "run", folder, out); why != whyInUse {
		t.Errorf("the second ended with %q", why)
	}
	heard.hearsNothing()
	_ = held.Close()
	if why := start(context.Background(), "run", folder, out); why != whyNotLinked {
		t.Errorf("after the first had ended: %q", why)
	}
}

func TestALinkKeepsNoContactsAndFetchesNoHistory(t *testing.T) {
	inside(t)
	ctx := context.Background()
	opened, err := openAccount(ctx)
	if err != nil {
		t.Fatal(err)
	}
	if !opened.ManualHistorySyncDownload || !opened.SynchronousAck || !opened.EnableDecryptedEventBuffer || opened.EnableAutoReconnect || !opened.DisableLoginAutoReconnect {
		t.Error("the client isn't set up as it has to be")
	}
	number := types.NewADJID(stranger, 0, 3)
	opened.Store.ID = &number
	opened.Store.Account = &waAdv.ADVSignedDeviceIdentity{Details: hash, AccountSignature: append(hash, hash...), AccountSignatureKey: hash, DeviceSignature: append(hash, hash...)}
	if err := opened.Store.Save(ctx); err != nil {
		t.Fatal(err)
	}
	if opened.linkedNumber() != stranger {
		t.Errorf("the linked number is %q", opened.linkedNumber())
	}
	for _, isFresh := range []bool{true, false} {
		opened.keepOnlyTheLink()
		if err := opened.Store.Contacts.PutContactName(ctx, phone(owner), "Some One", "Some"); err != nil {
			t.Error(err)
		}
		if found, err := opened.Store.Contacts.GetAllContacts(ctx); err != nil || len(found) != 0 {
			t.Errorf("contacts were kept: %v, %v", found, err)
		}
		if _, _, err := opened.Store.AppState.GetAppStateVersion(ctx, "regular"); !errors.Is(err, errNotKept) {
			t.Errorf("the contacts would be asked for: %v", err)
		}
		if err := opened.container.Close(); err != nil {
			t.Fatal(err)
		}
		if isFresh {
			if opened, err = openAccount(ctx); err != nil || !opened.isLinked() {
				t.Fatalf("the link was not kept: %v", err)
			}
		}
	}
}

func TestAServerThatNeverAnswersIsGivenUp(t *testing.T) {
	if waits := impatientClient().Transport.(*http.Transport).ResponseHeaderTimeout; waits != answerTime {
		t.Errorf("it waits %v", waits)
	}
}
