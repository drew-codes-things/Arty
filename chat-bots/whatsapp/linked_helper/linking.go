package main

import (
	"context"
	"io"
	"time"

	"go.mau.fi/whatsmeow"
	"go.mau.fi/whatsmeow/types/events"
)

const (
	linkingTime    = 160 * time.Second
	settlingTime   = 5 * time.Second
	browserName    = "Chrome (Linux)"
	whyBadNumber   = "bad_number"
	whyLinked      = "linked"
	whyIsLinked    = "is_linked"
	whyNoCode      = "no_code"
	whyNotEntered  = "not_entered"
	whyNotReached  = "not_reached"
	whyStopped     = "stopped"
	whyNotLinked   = "not_linked"
	whyTakenOff    = "taken_off"
	whyNotTakenOff = "not_taken_off"
)

func (c *connection) leaveMessagesWaiting() {
	c.client.AddEventHandlerWithSuccessStatus(func(event any) bool {
		c.note(event)
		_, isMessage := event.(*events.Message)
		return !isMessage
	})
}

func (c *connection) link(ctx context.Context, stop context.CancelFunc, commands io.Reader) string {
	defer stop()
	defer c.client.Disconnect()
	if c.client.isLinked() {
		if c.tellTheNumber() != nil {
			return whyStopped
		}
		return whyIsLinked
	}
	asked, err := readCommand(commands)
	if err != nil || asked.Do != "link" || !phoneNumber.MatchString(asked.To) {
		return whyBadNumber
	}
	go stopAtTheEndOf(commands, stop)
	c.leaveMessagesWaiting()
	why := c.pair(ctx, asked.To)
	if ctx.Err() != nil {
		return whyStopped
	}
	return why
}

func (c *connection) tellTheNumber() error {
	return c.out.say(report{Say: "number", ID: c.client.linkedNumber()})
}

func stopAtTheEndOf(commands io.Reader, stop context.CancelFunc) {
	defer stop()
	_, _ = io.Copy(io.Discard, commands)
}

func (c *connection) pair(ctx context.Context, number string) string {
	if c.client.Connect() != nil {
		return whyNotReached
	}
	limit := c.after(linkingTime)
	if isAsked, why := c.await(ctx, codeWanted, limit); !isAsked {
		return orElse(why, whyNotReached)
	}
	code, err := c.client.PairPhone(ctx, number, true, whatsmeow.PairClientChrome, browserName)
	if err != nil {
		return whyNoCode
	}
	if c.out.say(report{Say: "code", Code: code}) != nil {
		return whyStopped
	}
	if isPaired, why := c.await(ctx, paired, limit); why != "" || !isPaired && !c.isLinkSaved.Load() {
		return orElse(why, whyNotEntered)
	}
	if c.tellTheNumber() != nil {
		return whyStopped
	}
	c.client.keepOnlyTheLink()
	c.client.Disconnect()
	c.forgetChanges()
	if c.client.Connect() != nil {
		return whyNotReached
	}
	if isConnected, why := c.await(ctx, connected, c.after(connectingTime)); !isConnected {
		return orElse(why, whyNotReached)
	}
	if _, why := c.await(ctx, lost, c.after(settlingTime)); why != "" {
		return why
	}
	return whyLinked
}

func (c *connection) unlink(ctx context.Context) string {
	defer c.client.Disconnect()
	if !c.client.isLinked() {
		return whyNotLinked
	}
	c.leaveMessagesWaiting()
	if c.client.Connect() != nil {
		return whyNotTakenOff
	}
	isConnected, why := c.await(ctx, connected, c.after(connectingTime))
	if why == whyUnlinked {
		return whyTakenOff
	}
	leaving, stop := context.WithTimeout(ctx, answerTime)
	defer stop()
	if !isConnected || c.client.Logout(leaving) != nil {
		return whyNotTakenOff
	}
	return whyTakenOff
}

func orElse(why, otherwise string) string {
	if why == "" {
		return otherwise
	}
	return why
}
