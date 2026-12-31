[Arty](../README.md) / [Docs](README.md)

# Passing coding jobs to ArtyCode

With [ArtyCode](arty-cli-and-starfire.md) installed, Arty can hand it a coding job, follow it and report back. This is off
by default. Without it, or when ArtyCode doesn't answer, Arty answers coding questions itself, as always.

## Turning it on

In short, on Arty's computer:

1. In an account of its own, install [ArtyCode](https://github.com/drew-codes-things/ArtyCode) 1.6.0 or newer and log in with `arty-cli login`.
2. As that account, start it and leave it running: `arty-cli serve --project /srv/projects/webshop --permission-mode auto-edit`.
3. Copy its key (`arty-cli serve key` says where it is) to a file only the brain can read, such as `/srv/ai/secrets/artycode.key`.
4. In `brain.json`: `"arty_code": {"address": "http://127.0.0.1:7787/v1", "key_file": "/srv/ai/secrets/artycode.key", "folders": ["/srv/projects/webshop"]}`
5. Say "Have ArtyCode fix the login bug in webshop" and answer the Allow card. If something is missing, Arty says what.

The rest of this page explains each part, and a way in which the brain starts ArtyCode itself.

Add one setting to the live `brain.json`: how to start ArtyCode, the account it runs as, and the folders it may work in.

```json
"arty_code": {"command": ["arty-cli"], "account": "arty-code", "folders": ["/srv/projects/webshop"]}
```

`command` is a program on the brain's own machine, as a list, never a shell line. For each job the brain starts its local API
(`arty-cli serve`, on this machine only, on a free port) and ends it afterwards.

This form needs a brain that runs as root. A brain in [its own account](setup.md#its-own-account) can't start a program as someone
else, with or without `sudo`, so there `command` counts as not set up and the brain's log says why. Use the
[service](#when-the-brain-isnt-root) below instead.

`account` is needed: an account made for ArtyCode, neither root nor the brain's own. It keeps the brain's keys, settings and memory out
of ArtyCode's reach, as long as those files are private to the brain's account. Without it no job starts. Log in as that account once
(`arty-cli login`), and let it write in the folders you list. It gets none of the brain's environment apart from the path, language and
time zone. ArtyCode keeps its settings, its key and its conversations in that account's `~/.config/arty-cli`. A job can write there, so
what it leaves in those settings counts for the next job too. Install the program itself where that account can't write, such as `/opt`,
or a job could replace what the next one starts. The service below starts clean each time.

The code runner can't be used for this: it has no way out to the network and empties its folders after each run.

For an ArtyCode that is already running as a server, start it in the one folder it should work in:

```bash
arty-cli serve --project /srv/projects/webshop --permission-mode auto-edit
```

Then give the address it prints, which ends in `/v1`, and a file with its key (`arty-cli serve key` says where that is):

```json
"arty_code": {"address": "http://127.0.0.1:7787/v1", "key_file": "/srv/ai/secrets/artycode.key", "folders": ["/srv/projects/webshop"]}
```

Such a server works in that one folder only. A job for another folder isn't handed over. Run it as its own account too.

List each folder by its real path. A folder that is a link is ignored, and a path that leads out of a listed folder through a
link doesn't count. The brain must see the folder at the same path, because it checks the work there.

## When the brain isn't root

ArtyCode then runs as a service of its own, and the brain only talks to it over its address. Neither account gets rights over the other.
[`arty-code.service`](../services/optional/arty-code.service) is that service: one exact command, one folder, no rights of root. No
deploy installs it. Do this as root in the brain's container, with your own folder in place of `/srv/projects/webshop`:

1. Make the account, without a login, and hand it the project. The brain's group may read the folder and not change it:

   ```bash
   useradd --system --user-group --no-create-home --home-dir /run/arty-code --shell /usr/sbin/nologin arty-code
   chown -R arty-code:arty /srv/projects/webshop
   chmod -R u+rwX,g+rX,g-w,o= /srv/projects/webshop
   find /srv/projects/webshop -type d -exec chmod g+s {} +
   ```

   From then on the files belong to `arty-code`. A job can change what git or a build there runs, so use them in that folder only as that
   account (`runuser -u arty-code -- git commit ...`), never as root or as the brain's account, or work in a copy of your own.
2. Install ArtyCode as root with its own `install.sh`, from a copy only root can change. The program then belongs to root and the service
   can only read it:

   ```bash
   ARTY_CLI_HOME=/opt/arty-code ARTY_CLI_BIN=/opt/arty-code/bin bash /path/to/ArtyCode/install.sh
   chown -R root:root /opt/arty-code && chmod -R go-w /opt/arty-code
   ```
3. Log in and make the key, also as root. The settings stay in a folder of root that the service may only read:

   ```bash
   export XDG_CONFIG_HOME=/etc/arty-code
   /opt/arty-code/bin/arty-cli login
   /opt/arty-code/bin/arty-cli serve key
   [ -e /etc/arty-code/arty-cli/settings.json ] || echo '{}' > /etc/arty-code/arty-cli/settings.json
   unset XDG_CONFIG_HOME
   chown -R root:arty-code /etc/arty-code && chmod -R u=rwX,g=rX,o= /etc/arty-code
   ```

   Repeat the last line after you log in again or change a setting, and restart the service.
4. Copy the service, put your folder in its three places (`WorkingDirectory`, `ExecStart`, `ReadWritePaths`), and start it:

   ```bash
   install -m 644 services/optional/arty-code.service /etc/systemd/system/
   systemctl daemon-reload && systemctl enable --now arty-code
   ```
5. Give the brain its own copy of the key. ArtyCode refuses a key file that others can read:

   ```bash
   install -o arty -g arty -m 600 /etc/arty-code/arty-cli/serve.key /srv/ai/secrets/brain/arty-code.key
   ```
6. Set it in the live `brain.json`:

   ```json
   "arty_code": {"address": "http://127.0.0.1:7787/v1", "key_file": "/srv/ai/secrets/brain/arty-code.key", "folders": ["/srv/projects/webshop"]}
   ```

ArtyCode's own command sandbox can't run inside this service, so leave its `sandbox` setting off. `systemctl restart arty-code` ends
everything any job started there.

A job can write in the project folder and in temporary folders that go when the service stops. Each start makes a new home in
`/run/arty-code` and copies the login, the settings and the key into it from `/etc/arty-code`, so nothing a job wrote is run or read by
the next start. ArtyCode's conversations and anything it saved for later go too, also a login it renewed by itself. Sign-ins for its
extra tools aren't copied.

### Moving an install made by hand

For an `arty-cli serve` that you started yourself, or from a service you wrote, under another account. Do this as root too:

1. Wait until no job runs, take `arty_code` out of the live `brain.json`, and stop the old server and whatever starts it again. This
   must then list no server:

   ```bash
   ss -ltn 'sport = :7787'
   ```
2. Do steps 1 and 2 above. If the account `arty-code` exists already, leave out `useradd` and change it instead. The first line shows
   its old home. Write that down, because after the second line `~arty-code/.config/arty-cli` is the live copy of the service:

   ```bash
   getent passwd arty-code | cut -d: -f6
   usermod --home /run/arty-code --shell /usr/sbin/nologin arty-code
   ```
3. Do step 3. Log in anew and make a new key. Don't copy the old files, because a job could have read or changed them. Look in the old
   `settings.json` and type over only what you know.
4. Do steps 4 to 6, also when the brain already had a key: it needs the new one.
5. Try a small job. Then withdraw the old login in Arty and remove the old program and `.config/arty-cli` in the old home you
   wrote down (for another account, in that account's home), which also holds its conversations. Never remove
   `~arty-code/.config/arty-cli`: that is the live copy now.

## Using it

- "Fix the login bug in webshop" or "Have ArtyCode add tests in webshop". Only words you typed yourself start a job, and only when they
  name one listed folder (or ArtyCode, when just one is listed). Other coding questions are answered as before.
- An Allow card shows the job, the folder, what ArtyCode may do and under which account. Nothing starts before your yes. Don't count on
  a sandbox: a command can do all that account may.
- Edits land directly in the folder. Arty can't undo them: its "undo that" only takes back what it added itself, such as a reminder, and
  the brain may not write in the project. Commit or copy your work first.
- "How is ArtyCode doing?" gives the last step, and "stop ArtyCode" ends the job.
- ArtyCode changes files in the folder without asking. Commands that do more than look, anything outside the folder and its other
  questions come to you as a card while it waits. Your yes or no goes straight back to it, and a yes counts for that one question.
  Words you add to the answer follow as its next request, because ArtyCode itself only takes a yes or a no.
- Each question has a card of its own, and an answer counts for that card only. A button or link from an earlier question is refused.
- The report says "finished" only when ArtyCode does. When its own verdict is anything but a plain "done", when steps of its plan are
  open or when its own checks had not all passed, the report says that first. The job then isn't shown as done, unless it changed no files and
  only its checks failed.
- Arty reads that verdict only from a line, heading or table column called outcome, status, result or verdict (outcome goes first), or from DONE, PARTIAL, BLOCKED, UNVERIFIED or NOT DONE alone
  at the start of a line, never from running text. When it is anything but "done" without a remark such as "not", "but" or "failed", the job isn't called done and the report shows you that line in ArtyCode's own words.
- The report names the tests, builds and lints in ArtyCode's own record and how each ended, or says that there were none.
- The report keeps apart what ArtyCode said and what Arty saw: which files changed while it worked, and any changed test file
  that Arty ran on its own in the [code runner](setup.md). Arty never runs the project's whole test suite.
- When a job changed something git can run by itself, the report starts with a warning that names each difference. Read those before you
  use git there. Arty compares each setting and the files it includes or names, every hook folder in effect (also one set with
  `core.hooksPath` or reached through a link), drivers named in `.gitattributes`, `.gitmodules`, and every repository and `.git` file in
  the project, also in ignored folders such as `venv`. It asks git itself (2.36 or newer) what the settings are and where the hooks lie, with
  questions that start no program, and never runs git commands that would. It doesn't follow what a hook starts in turn, or git settings
  of your own account that the brain can't see.
- The report says that it "could not check everything", with the reason, when git is missing or too old or can't answer a question,
  for example about broken settings. The reason names the question, never git's own error text, which can hold values. It also says so,
  and names the place, when git would read a file or folder that Arty can't look into, also a file that the settings include.
  It says the same when a project is too large: the comparison stops after 30 seconds, 100,000 folders, 50,000 finds or 500 MB read.
- Six things are not compared, so look at them yourself: a program that a bare repository inside the project names by a path from
  another folder, repositories outside the project that a link in it leads to, files that get a driver through a macro (`[attr]`) in
  `.gitattributes`, the attributes file of your own account (`~/.config/git/attributes`), a program that a setting names through a
  variable, such as `$HOME/x.sh`, and what lies in a closed folder that git has no files in, such as a database's. Arty names such a
  folder only when a job adds, closes, opens or removes it.
- An ordinary commit, branch, merge, rebase, stash, tag, fetch, push or worktree (also its lock) and LFS data give no warning.

It works in your ordinary chats only, not in private, group, shared or test chats. A device needs **Arty CLI** switched on.

## Limits

- One job at a time, also while it waits for your answer. A question waits one hour, then the job ends and the next one starts. What it
  had changed stays in the folder.
- A job ends after 35 minutes of silence (ArtyCode lets one command run for 30), after 2 hours of work, after 40 questions, or when it sends more than 128 MB.
- When a job ends, everything started for it is ended too, also a program that wiped its environment and left its group. Arty names what
  it couldn't end, and says so when the job ended the program that keeps track. Out of reach is work handed to another service, such as
  `cron`, `at`, a container or another computer.
- A server at an address is asked to end the session, and Arty tells you when it didn't confirm that. A program there that wiped its
  environment and left its group keeps running until that server's service is restarted. Arty can't see it.
- With ArtyCode's own setting that works in a copy of the project (`sandbox`, unless `sandboxReview` is `false`), no job is handed over,
  because the changes would stay in the copy and its local API can't bring them back. Arty says so and names the setting.
- A stop, a restart or a crash of the brain ends a running job, also one that waits for an answer. At an address the brain asks the server to end
  the session, once when it stops and again when it starts, in case it was cut off. If the server doesn't confirm that, or the address
  in the settings has changed since, Arty tells you: ArtyCode may then still be working, and the next job may be turned down until you
  end the session there or restart that server. A job that hasn't started yet is kept.
- Go back to an older version of the brain and a coding job in line stays there untouched: that version neither starts nor ends it. It goes on
  once the newer version is back.
- One answer from the server's API may take 15 seconds, and ending a session 20 (3 when the brain started ArtyCode itself), also when the reply trickles in. A stop cuts short a wait for an ArtyCode the brain started.
