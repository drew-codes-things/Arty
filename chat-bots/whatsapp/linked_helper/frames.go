package main

import (
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"sync"
)

const (
	helperVersion    = 1
	mostHeaderBytes  = 1 << 20
	mostFileBytes    = 20 << 20
	frameLengthBytes = 8
)

var errBadFrame = errors.New("a frame is too big or not understood")

type command struct {
	Do      string `json:"do"`
	Call    uint64 `json:"call"`
	Number  uint64 `json:"number"`
	To      string `json:"to"`
	Text    string `json:"text"`
	Name    string `json:"name"`
	Mime    string `json:"mime"`
	File    string `json:"file"`
	Chat    string `json:"chat"`
	Message string `json:"message"`
	data    []byte
}

type report struct {
	Say         string    `json:"say"`
	Version     int       `json:"version,omitempty"`
	Call        uint64    `json:"call,omitempty"`
	Number      uint64    `json:"number,omitempty"`
	Message     *incoming `json:"message,omitempty"`
	ID          string    `json:"id,omitempty"`
	At          int64     `json:"at,omitempty"`
	Code        string    `json:"code,omitempty"`
	Why         string    `json:"why,omitempty"`
	IsRefused   bool      `json:"is_refused,omitempty"`
	WaitSeconds int       `json:"wait_seconds,omitempty"`
	data        []byte
}

type reporter struct {
	lock sync.Mutex
	to   io.Writer
}

func (r *reporter) say(told report) error {
	header, err := json.Marshal(told)
	if err != nil {
		return err
	}
	return r.write(header, told.data)
}

func (r *reporter) write(header, data []byte) error {
	if len(header) > mostHeaderBytes || len(data) > mostFileBytes {
		return errBadFrame
	}
	lengths := make([]byte, frameLengthBytes, frameLengthBytes+len(header))
	binary.BigEndian.PutUint32(lengths, uint32(len(header)))
	binary.BigEndian.PutUint32(lengths[4:], uint32(len(data)))
	r.lock.Lock()
	defer r.lock.Unlock()
	if _, err := r.to.Write(append(lengths, header...)); err != nil {
		return err
	}
	_, err := r.to.Write(data)
	return err
}

func readCommand(from io.Reader) (command, error) {
	lengths := make([]byte, frameLengthBytes)
	if _, err := io.ReadFull(from, lengths); err != nil {
		return command{}, err
	}
	headerBytes, dataBytes := binary.BigEndian.Uint32(lengths), binary.BigEndian.Uint32(lengths[4:])
	if headerBytes > mostHeaderBytes || dataBytes > mostFileBytes {
		return command{}, errBadFrame
	}
	body := make([]byte, int(headerBytes)+int(dataBytes))
	if _, err := io.ReadFull(from, body); err != nil {
		return command{}, err
	}
	var asked command
	if err := json.Unmarshal(body[:headerBytes], &asked); err != nil {
		return command{}, errBadFrame
	}
	asked.data = body[headerBytes:]
	return asked, nil
}
