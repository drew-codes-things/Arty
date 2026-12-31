package main

import (
	"context"
	"sync/atomic"
	"time"

	"go.mau.fi/whatsmeow/types/events"
)

const (
	firstWait         = 2 * time.Second
	mostWait          = 5 * time.Minute
	steadyTime        = time.Minute
	connectingTime    = time.Minute
	mostSilence       = 3 * time.Minute
	mostChangesAtOnce = 16
)

const (
	whyUnlinked = "unlinked"
	whyReplaced = "replaced"
	whyOutdated = "outdated"
	whyBanned   = "banned"
	whyRefused  = "refused"
)

type change int

const (
	connected change = iota
	lost
	codeWanted
	paired
)

type connection struct {
	client      client
	out         *reporter
	changes     chan change
	ended       chan string
	now         func() time.Time
	after       func(time.Duration) <-chan time.Time
	isLinkSaved atomic.Bool
}

func newConnection(to client, out *reporter) *connection {
	return &connection{client: to, out: out, changes: make(chan change, mostChangesAtOnce), ended: make(chan string, 1), now: time.Now, after: time.After}
}

func (c *connection) note(event any) {
	switch told := event.(type) {
	case *events.Connected:
		c.changed(connected)
	case *events.QR:
		c.changed(codeWanted)
	case *events.PairSuccess:
		c.isLinkSaved.Store(true)
	case *events.ManualLoginReconnect:
		c.changed(paired)
	case *events.Disconnected, *events.StreamError:
		c.changed(lost)
	case *events.KeepAliveTimeout:
		if c.now().Sub(told.LastSuccess) > mostSilence {
			c.changed(lost)
		}
	case *events.LoggedOut:
		c.end(whyUnlinked)
	case *events.StreamReplaced:
		c.end(whyReplaced)
	case *events.ClientOutdated:
		c.end(whyOutdated)
	case *events.TemporaryBan:
		c.end(whyBanned)
	case *events.ConnectFailure, *events.PairError:
		c.end(whyRefused)
	}
}

func (c *connection) changed(told change) {
	select {
	case c.changes <- told:
	default:
	}
}

func (c *connection) end(why string) {
	select {
	case c.ended <- why:
	default:
	}
}

func (c *connection) forgetChanges() {
	for {
		select {
		case <-c.changes:
		default:
			return
		}
	}
}

func (c *connection) await(ctx context.Context, wanted change, limit <-chan time.Time) (isThere bool, why string) {
	for {
		select {
		case told := <-c.changes:
			if told == wanted {
				return true, ""
			}
			if told == lost {
				return false, ""
			}
		case why := <-c.ended:
			return false, why
		case <-limit:
			return false, ""
		case <-ctx.Done():
			return false, ""
		}
	}
}

func (c *connection) stay(ctx context.Context) string {
	wait := firstWait
	for ctx.Err() == nil {
		c.forgetChanges()
		wasSteady, why := c.connectOnce(ctx)
		c.client.Disconnect()
		if why != "" || ctx.Err() != nil {
			return why
		}
		if wasSteady {
			wait = firstWait
		}
		if c.out.say(report{Say: "waiting", WaitSeconds: int(wait.Seconds())}) != nil {
			return ""
		}
		select {
		case <-c.after(wait):
		case why := <-c.ended:
			return why
		case <-ctx.Done():
		}
		wait = min(wait*2, mostWait)
	}
	return ""
}

func (c *connection) connectOnce(ctx context.Context) (wasSteady bool, why string) {
	if c.client.Connect() != nil {
		return false, ""
	}
	isConnected, why := c.await(ctx, connected, c.after(connectingTime))
	if !isConnected {
		return false, why
	}
	since := c.now()
	if c.out.say(report{Say: "connected"}) != nil {
		return false, ""
	}
	_, why = c.await(ctx, lost, nil)
	return c.now().Sub(since) >= steadyTime, why
}
