package main

import (
	"bytes"
	"context"
	"errors"
	"io"
	"reflect"
	"sync/atomic"
	"testing"
	"time"

	"go.mau.fi/whatsmeow/types/events"
)

func untilStopped() (context.Context, context.CancelFunc) {
	return context.WithCancel(context.Background())
}

func timesUp(time.Duration) <-chan time.Time {
	up := make(chan time.Time, 1)
	up <- time.Time{}
	return up
}

func TestTheWaitsGrowUntilAConnectionLasted(t *testing.T) {
	out, heard := listen(t)
	ctx, stop := context.WithCancel(context.Background())
	defer stop()
	client := &standIn{}
	made := newConnection(client, out)
	made.after = func(wait time.Duration) <-chan time.Time {
		if wait == connectingTime {
			return nil
		}
		return timesUp(wait)
	}
	var clock atomic.Int64
	made.now = func() time.Time { return time.Unix(clock.Load(), 0) }
	client.connect = func(attempt int) error {
		if attempt < 10 {
			return errors.New("no way there")
		}
		go func() {
			made.note(&events.Connected{})
			if attempt == 11 {
				soon(t, "the news", func() bool { return len(heard.told) > 11 })
				clock.Add(int64(steadyTime.Seconds()))
			}
			made.note(&events.Disconnected{})
		}()
		if attempt == 12 {
			stop()
		}
		return nil
	}
	if why := made.stay(ctx); why != "" {
		t.Errorf("it ended with %q", why)
	}
	var waits []int
	for len(heard.told) > 0 {
		if told := <-heard.told; told.Say == "waiting" {
			waits = append(waits, told.WaitSeconds)
		}
	}
	if wanted := []int{2, 4, 8, 16, 32, 64, 128, 256, 300, 300, 2}; !reflect.DeepEqual(waits, wanted) {
		t.Errorf("the waits were %v", waits)
	}
}

func TestAfterAFinalNoItIsNotTriedAgain(t *testing.T) {
	cases := map[string]any{whyUnlinked: &events.LoggedOut{}, whyReplaced: &events.StreamReplaced{}, whyOutdated: &events.ClientOutdated{},
		whyBanned: &events.TemporaryBan{}, whyRefused: &events.ConnectFailure{}}
	for wanted, event := range cases {
		client := &standIn{}
		_, _, _, ended := running(t, client)
		client.tell(event)
		if why := result(t, ended); why != wanted {
			t.Errorf("%T ended it with %q", event, why)
		}
		if done := client.noted(); !reflect.DeepEqual(done, []string{"connect", "disconnect"}) {
			t.Errorf("%T: %v", event, done)
		}
	}
}

func TestALongSilenceCountsAsLost(t *testing.T) {
	made := newConnection(&standIn{}, nil)
	made.note(&events.KeepAliveTimeout{LastSuccess: time.Now()})
	if len(made.changes) != 0 {
		t.Error("one missed answer ended the connection")
	}
	made.note(&events.KeepAliveTimeout{LastSuccess: time.Now().Add(-mostSilence - time.Second)})
	if len(made.changes) != 1 {
		t.Error("a long silence was not noticed")
	}
}

func TestAFloodOfNewsNeverBlocks(t *testing.T) {
	made := newConnection(&standIn{}, nil)
	for range 100 {
		made.note(&events.Disconnected{})
		made.note(&events.LoggedOut{})
	}
	if why := <-made.ended; why != whyUnlinked {
		t.Errorf("it ended with %q", why)
	}
}

func linking(t *testing.T, client *standIn, number string) (*connection, *listener, <-chan string) {
	out, heard := listen(t)
	made := newConnection(client, out)
	made.after = func(wait time.Duration) <-chan time.Time {
		if wait == settlingTime {
			return timesUp(wait)
		}
		return nil
	}
	ended := make(chan string, 1)
	from, to := io.Pipe()
	t.Cleanup(func() { _ = to.Close() })
	asked := framed(t, command{Do: "link", To: number})
	go func() { _, _ = to.Write(asked) }()
	ctx, stop := untilStopped()
	go func() { ended <- made.link(ctx, stop, from) }()
	return made, heard, ended
}

func TestLinkingShowsTheCodeAndTakesNoMessage(t *testing.T) {
	client := &standIn{}
	_, heard, ended := linking(t, client, stranger)
	soon(t, "a connection", func() bool { return len(client.noted()) == 1 })
	client.tell(&events.QR{})
	if told := heard.next("code"); told.Code != "ABCD-1234" {
		t.Errorf("%+v", told.report)
	}
	client.tell(&events.PairSuccess{})
	client.tell(&events.ManualLoginReconnect{})
	soon(t, "the second connection", func() bool { return len(client.noted()) == 5 })
	if client.tell(messageFrom(phone(owner), text("hi"))) {
		t.Error("a message counted as received while linking")
	}
	client.tell(&events.Connected{})
	if why := result(t, ended); why != whyLinked {
		t.Errorf("it ended with %q", why)
	}
	wanted := []string{"connect", "pair " + stranger, "keep only the link", "disconnect", "connect", "disconnect"}
	if done := client.noted(); !reflect.DeepEqual(done, wanted) {
		t.Errorf("%v", done)
	}
}

func TestACodeThatWasTakenIsNotCalledMissedWhenTheConnectionDrops(t *testing.T) {
	client := &standIn{linkedTo: stranger}
	_, heard, ended := linking(t, client, stranger)
	soon(t, "a connection", func() bool { return len(client.noted()) == 1 })
	client.tell(&events.QR{})
	heard.next("code")
	client.tell(&events.PairSuccess{})
	client.tell(&events.Disconnected{})
	if told := heard.next("number"); told.ID != stranger {
		t.Errorf("%+v", told.report)
	}
	soon(t, "the second connection", func() bool { return len(client.noted()) == 5 })
	client.tell(&events.Connected{})
	if why := result(t, ended); why != whyLinked {
		t.Errorf("it ended with %q", why)
	}
}

func TestWhyLinkingFailed(t *testing.T) {
	failing := func(attempt int) error { return errors.New("no way there") }
	cases := []struct {
		client *standIn
		number string
		told   []any
		wanted string
	}{
		{&standIn{hasLink: true}, stranger, nil, whyIsLinked}, {&standIn{}, "me", nil, whyBadNumber},
		{&standIn{connect: failing}, stranger, nil, whyNotReached},
		{&standIn{}, stranger, []any{&events.ClientOutdated{}}, whyOutdated},
		{&standIn{pairError: errors.New("no")}, stranger, []any{&events.QR{}}, whyNoCode},
		{&standIn{}, stranger, []any{&events.QR{}, &events.Disconnected{}}, whyNotEntered},
		{&standIn{}, stranger, []any{&events.QR{}, &events.PairError{}}, whyRefused},
		{&standIn{}, stranger, []any{&events.QR{}, &events.PairSuccess{}, &events.TemporaryBan{}}, whyBanned},
	}
	for _, tried := range cases {
		_, _, ended := linking(t, tried.client, tried.number)
		if tried.told != nil {
			soon(t, "a connection", func() bool { return len(tried.client.noted()) > 0 })
		}
		for _, event := range tried.told {
			tried.client.tell(event)
		}
		if why := result(t, ended); why != tried.wanted {
			t.Errorf("%q instead of %q", why, tried.wanted)
		}
	}
}

func TestTheLinkedNumberIsToldAlsoWhenTheReconnectFails(t *testing.T) {
	client := &standIn{linkedTo: stranger, connect: func(attempt int) error {
		if attempt == 2 {
			return errors.New("no way there")
		}
		return nil
	}}
	_, heard, ended := linking(t, client, owner)
	soon(t, "a connection", func() bool { return len(client.noted()) == 1 })
	client.tell(&events.QR{})
	heard.next("code")
	client.tell(&events.ManualLoginReconnect{})
	if told := heard.next("number"); told.ID != stranger {
		t.Errorf("%+v", told.report)
	}
	if why := result(t, ended); why != whyNotReached {
		t.Errorf("it ended with %q", why)
	}
}

func TestANumberThatIsLinkedAlreadyIsTold(t *testing.T) {
	_, heard, ended := linking(t, &standIn{hasLink: true, linkedTo: stranger}, owner)
	if told := heard.next("number"); told.ID != stranger {
		t.Errorf("%+v", told.report)
	}
	if why := result(t, ended); why != whyIsLinked {
		t.Errorf("it ended with %q", why)
	}
}

func TestLinkingStopsWithTheSetup(t *testing.T) {
	client, asked := &standIn{}, framed(t, command{Do: "link", To: stranger})
	out, _ := listen(t)
	ctx, stop := untilStopped()
	if why := newConnection(client, out).link(ctx, stop, bytes.NewReader(asked)); why != whyStopped {
		t.Errorf("it ended with %q", why)
	}
}

func TestUnlinkingTellsWhatsApp(t *testing.T) {
	cases := []struct {
		client *standIn
		event  any
		wanted string
	}{
		{&standIn{}, nil, whyNotLinked}, {&standIn{hasLink: true}, &events.Connected{}, whyTakenOff},
		{&standIn{hasLink: true}, &events.LoggedOut{}, whyTakenOff}, {&standIn{hasLink: true}, &events.Disconnected{}, whyNotTakenOff},
		{&standIn{hasLink: true, logoutError: errors.New("no")}, &events.Connected{}, whyNotTakenOff},
	}
	for _, tried := range cases {
		out, _ := listen(t)
		ended := make(chan string, 1)
		go func() { ended <- newConnection(tried.client, out).unlink(context.Background()) }()
		if tried.event != nil {
			soon(t, "a connection", func() bool { return len(tried.client.noted()) > 0 })
			tried.client.tell(tried.event)
		}
		if why := result(t, ended); why != tried.wanted {
			t.Errorf("%T: %q instead of %q", tried.event, why, tried.wanted)
		}
	}
}
