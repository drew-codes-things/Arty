package main

import (
	"context"
	"errors"
	"os"
	"os/signal"
	"syscall"
)

const (
	lockFile        = "lock"
	privateFolder   = 0o700
	privateFile     = 0o600
	othersMayNot    = 0o077
	whyInUse        = "in_use"
	whyBadState     = "bad_state"
	wrongUseStatus  = 2
	argumentsNeeded = 3
)

var errNotPrivate = errors.New("the folder of the link isn't this user's own")

func main() {
	if len(os.Args) != argumentsNeeded {
		os.Exit(wrongUseStatus)
	}
	out := &reporter{to: os.Stdout}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, os.Interrupt)
	defer stop()
	why := start(ctx, os.Args[1], os.Args[2], out)
	_ = out.say(report{Say: "ended", Why: why})
}

func start(ctx context.Context, job, folder string, out *reporter) string {
	syscall.Umask(othersMayNot)
	if err := enter(folder); err != nil {
		return whyBadState
	}
	lock, why := lockHere()
	if why != "" {
		return why
	}
	defer lock.Close()
	if out.say(report{Say: "hello", Version: helperVersion}) != nil {
		return whyStopped
	}
	ctx, stop := context.WithCancel(ctx)
	defer stop()
	opened, err := openAccount(ctx)
	if err != nil {
		return whyBadState
	}
	defer opened.container.Close()
	switch job {
	case "link":
		return newConnection(opened, out).link(ctx, stop, os.Stdin)
	case "unlink":
		return newConnection(opened, out).unlink(ctx)
	}
	if !opened.isLinked() {
		return whyNotLinked
	}
	return newService(opened, out).run(ctx, stop, os.Stdin)
}

func enter(folder string) error {
	if err := os.Mkdir(folder, privateFolder); err != nil && !errors.Is(err, os.ErrExist) {
		return err
	}
	found, err := os.Lstat(folder)
	if err != nil {
		return err
	}
	owner, isKnown := found.Sys().(*syscall.Stat_t)
	if !found.IsDir() || !isKnown || int(owner.Uid) != os.Geteuid() {
		return errNotPrivate
	}
	if err := os.Chmod(folder, privateFolder); err != nil {
		return err
	}
	return os.Chdir(folder)
}

func lockHere() (*os.File, string) {
	lock, err := os.OpenFile(lockFile, os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, privateFile)
	if err != nil {
		return nil, whyBadState
	}
	if err := syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		return nil, errorsWhy(err, lock)
	}
	return lock, ""
}

func errorsWhy(err error, lock *os.File) string {
	_ = lock.Close()
	if errors.Is(err, syscall.EWOULDBLOCK) {
		return whyInUse
	}
	return whyBadState
}
