import os
import random
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import computer, plain_line
from test_private_files_in_commands import ASKS, REFUSED, RUNS, gate, home, needs_git, on_platform

pytestmark = pytest.mark.usefixtures("all_of_home_has_a_yes")

needs_bash = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
MADE_UP = "made-up-secret"
PRIVATE_PLACES = ["proj/.env", "[x]/.env", "[id]/app/.env", "@(x)/.env", "My Files/.env", ".ssh/id_rsa", ".netrc", "moved/voice_print.json",
                  "moved/portal_token"]


EVERYDAY = {
    ("linux", RUNS): r"""
git status
git -C proj status
git -C proj diff
git -C proj diff --stat
git -C proj diff HEAD~1
git -C proj log --oneline -10
git -C proj log --oneline --graph --all
git -C proj log --format="%h %s"
git -C proj log --since="2 days ago"
git -C proj show HEAD
git -C proj show HEAD^
git -C proj show HEAD:README.md
git -C proj branch -a
git -C proj blame src/app.py
git -C proj add README.md
git -C proj commit -m "fix: read the file again"
git -C proj commit -m "fix: don't crash"
git -C proj grep -n TODO
git -C proj ls-files
git -C proj stash list
cd proj && git status
cd proj && git log -3
ls
ls -la
ls -la proj
ls proj/*.md
ls "My Files"
ls "My Files"/*.txt
ls ~/Documents
ls proj/src proj/voice
ls -lt | head -5
cat proj/README.md
cat proj/src/app.py | head -20
cat proj/*.md
cat Documents/notes.txt 2>/dev/null
head -20 proj/README.md
tail -n 50 Documents/notes.txt
wc -l proj/src/*.py
sort Documents/notes.txt | uniq -c
diff proj/README.md Documents/notes.txt
grep -n "TODO" proj/src/app.py
grep -rn TODO proj/src
grep -i "a.*b" Documents/notes.txt
grep -E "^(a|b)" proj/README.md
grep -v '^$' proj/README.md
rg TODO proj/src
find proj -name "*.py"
find proj -type f | wc -l
stat proj/README.md
file proj/README.md
du -sh proj
du -sh proj/* | sort -h
df -h
df -h /
free -h
uptime
uname -a
whoami
date
date "+%Y-%m-%d %H:%M"
which python3
ps aux
ps aux | grep python
pgrep -af python
top -bn1 | head -20
python3 --version
python3 -m pytest
cd proj && python3 -m pytest -q
cd proj && python3 -m pytest tests/test_app.py -k "a or b"
pip list
pip show requests
npm ls
npm test
cd proj && npm test
cd proj && npm run build
node --version
cd proj && make test
cargo test
systemctl status nginx
systemctl --user status
systemctl list-units --failed
journalctl -n 50
journalctl -u nginx --since today
journalctl -u nginx --since "1 hour ago"
journalctl -b -p err
ip addr
ping -c 1 example.com
curl -s https://example.com
curl -I https://example.com
jq . proj/package.json
jq '.scripts' proj/package.json
sed -n 1,20p proj/README.md
sed -n '1,20p' proj/README.md
awk '{print $1}' Documents/notes.txt
cut -d: -f1 /etc/passwd
echo hello
echo "done"
grep -rn "def main" proj --include="*.py"
grep -rn TODO proj --include=*.py
""",
    ("linux", ASKS): r"""
git -C proj show stash@{0}
cat "$HOME/Documents/notes.txt"
""",
    ("win32", RUNS): r"""
dir
dir proj
dir proj\*.md
dir "My Files"
dir /b proj
ls
gci
gci proj
gci proj -Recurse
gci proj -Recurse -Filter *.py
gci proj | sort Length
gci proj | select Name, Length
gc proj\README.md
gc "My Files\a.txt"
gc proj\src\*.py
type proj\README.md
Get-Content proj\README.md -Tail 20
Get-ChildItem ~\Documents
Select-String TODO proj\src\app.py
Select-String -Pattern "def main" -Path proj\src\*.py
findstr /n "todo" proj\README.md
Get-Process
Get-Process | sort CPU -Descending | select -First 10
Get-Service
Get-Date
tasklist
tasklist | findstr python
ipconfig /all
systeminfo
whoami
ping example.com
where.exe python
Test-Path proj
mkdir proj\new
git status
git -C proj diff
cd proj; git status
cd proj; git log --oneline -5
git -C proj commit -m "fix: read again"
python --version
python -m pytest
npm test
Get-PSDrive
""",
    ("win32", ASKS): r"""
gci proj | ? { $_.Length -gt 1MB }
gci $HOME\Documents
cmd /c ver
""",
}


ASKS_NOW = {
    "linux": r"""
cat proj/.en[x"]"v]
cat moved/[x"]"v]oice_print.json
cd .s[x"]"s]h && cat id_rsa
cat "proj"/.en["!"v]
cat proj/.en[x\]v]
cat proj/.en{},v}
cat [x]/.env
cat "[x]/.env"
cat "[x]"/.env
cat "@(x)"/.en?
cd "[id]/app" && cat .env
cd "[x]" && cat .e*
grep -r made proj
grep -r made .
rg made proj
diff -r proj Documents
git -C proj grep --no-index made
find proj -type f -exec cat {} +
find proj -type f | xargs cat
cat proj/$x
cat proj/`echo .env`
cat < Documents/notes.txt
echo a > b
ls &
ls;
cd pro* && ls
git -C pro* log
diff Documents proj
diff proj Documents
cmp Documents proj
npm run env
npm --silent run env
npm run --silent print-keys
yarn run env
env
printenv
set
docker inspect web
docker compose config
systemctl --user show
systemctl cat web
cat $HOME
echo $TOKEN
echo $HOME/x
[ -f proj/.env ] && cat proj/.env
[ -f pro* ]
grep x Documents/notes.txt -fproj/.env
cat Documents/notes.txt # x
eval ls
bash -c "ls"
cat Documents/“notes”.txt
cat Documents/not\es.txt
""",
    "win32": r"""
[IO.Directory]::GetFiles(${env:USERPRO`FILE} + '\arty\apps\desktop') | gc
git -C ${env:USERPRO`FILE}\arty log -p
gc 'proj/.en[x`]v]'
gc proj/.e[[:n:]v
gc 'proj/.e[[:n:]v'
gc [x]/.env
gc proj\EN~1
gc proj\.env.
gc proj\*
gci proj | gc
gci proj -Recurse | sls made
gci proj | foreach OpenText | foreach ReadToEnd
sls made proj\*
findstr made proj\*
copy proj\README.md Documents
Copy-Item -Recurse proj C:\x
powershell -c "ls"
cmd /c dir
wsl ls
python -c "print(open(chr(46)).read())"
gc proj\\README.md
gc %TEMP%
gc Documents\n^otes.txt
gc Microsoft.PowerShell.Core\FileSystem::proj\README.md
gc "\\server\x\a.txt"
python -u -c "print(1)"
python -m timeit "open(1)"
py -c "print(1)"
node -p "1"
node --eval "1"
deno eval "1"
gci linked | gc
more proj\*
type proj\*
sort.exe proj\*
diff Documents proj
fc.exe proj\* Documents\*
npm run env
npm run print-keys
npx env
env
printenv
set
gci env:
gc -Path Env:TOKEN
cd env:; ls
docker inspect web
docker compose config
docker-compose -f a.yml config
docker exec web env
nerdctl inspect web
git config --list
git remote -v
pip config list
. proj\README.md
source proj\README.md
""",
}


@pytest.fixture
def private_home(home):
    for name in PRIVATE_PLACES:
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text(f"{MADE_UP}\n")
    (home / "linked").mkdir()
    (home / "linked" / "a.txt").symlink_to(home / ".ssh" / "id_rsa")
    return home


@needs_git
@pytest.mark.parametrize("platform,answer", EVERYDAY)
def test_everyday_lines_are_plain_enough(home, monkeypatch, platform, answer):
    on_platform(monkeypatch, platform)
    (home / "My Files").mkdir()
    lines = EVERYDAY[platform, answer].strip().splitlines()
    assert [line for line in lines if gate(line) != answer] == []


@needs_git
@pytest.mark.parametrize("platform", ASKS_NOW)
def test_a_line_that_is_not_plain_or_reaches_a_private_file_never_runs_alone(private_home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert [line for line in ASKS_NOW[platform].strip().splitlines() if gate(line) == RUNS] == []


@needs_git
def test_a_line_break_in_a_pattern_asks_on_windows(private_home, monkeypatch):
    on_platform(monkeypatch, "win32")
    assert gate("gc 'proj/.en[`\n-z]'") != RUNS


@needs_git
def test_a_folder_with_signs_in_its_name_is_no_way_round(private_home):
    assert gate("cat .env", "~/[id]/app") != RUNS
    assert gate("cat .e*", "~/[x]") != RUNS


@needs_git
def test_a_question_about_the_wording_does_not_mark_the_folder_as_changed(home, monkeypatch):
    remembered = []
    monkeypatch.setattr(computer, "_remember_written", remembered.append)
    assert gate('cat "$HOME/Documents/notes.txt"', "~/proj") == ASKS
    assert remembered == []


@needs_git
def test_only_a_listing_that_is_handed_on_counts_as_read_on_windows(private_home, monkeypatch):
    on_platform(monkeypatch, "win32")
    assert gate("dir proj; npm test") == RUNS
    assert gate("dir proj | gc") == ASKS


@pytest.mark.parametrize("line,words", [
    ('cat "My Files"/*.txt', ["cat", "My Files/*.txt"]), ("ls ~/a | head -5 2>&1", ["ls", "~/a", "head", "-5"]),
    (r"cat My\ Files/a.txt", ["cat", "My Files/a.txt"]), (r"ls My\ Files/*.txt", ["ls", "My Files/*.txt"]),
    ("echo $HOME $PATH", ["echo", "$HOME", "$PATH"]), ("[ -d proj ]", ["proj"]), ('[ -f "a b" ] && echo y', ["a b", "echo", "y"]),
    ("git show HEAD~1 HEAD^", ["git", "show", "HEAD~1", "HEAD^"]), ("cat größe.txt", ["cat", "größe.txt"]),
    ('git commit -m "don\'t"', ["git", "commit", "-m", "don't"]), ("ls a||ls b", ["ls", "a", "ls", "b"])])
def test_plain_words_are_read_as_the_shell_reads_them(line, words):
    assert plain_line.words(line) == words


@pytest.mark.parametrize("line", [
    "", " ", "|ls", "ls |", "ls && && ls", "ls & ls", "ls\nls", "ls\tx", "cat a2>/dev/null", "ls 2>/dev/nullx", "ls 2>x", "cat 'a", 'cat a"b"',
    'cat "a"b', 'cat *"a"', 'cat "a*"/b?', "cat ~root/x", "cat a:~/x", "cat ﬁle", "cat ａ", "cat e\u0301", "cat \u3164", "cat \u1160",
    "[ -f a* ]", "[ -x a ]", "[ -f a ] b", "ls [ -f a ]", "[ -f a", "[ ! -f a ]", "echo $HOME/x", 'echo "$HOME"', "echo ${HOME}", "cat $HOME",
    "echo $TOKEN", "ls; $HOME", "echo x; cat $HOME", r"cat a\b", r"cat a\\ b", r"cat 'a'\ b",
    'cat */"a"', "cat a\u200bb", "cat a\u00a0b", "cat a{b,c}", "cat ?(a)", "cat a!b", "cat a#b"])
def test_what_the_grammar_does_not_know_is_not_plain(line):
    assert plain_line.words(line) is None


@pytest.mark.parametrize("line", [
    "gc a::b", "gc \\\\server\\a", 'gc "a\\"', "gc %a%", "gc a^b", "gc $a", "gc a`b", "gc 'a[b]'", "gc a~1", "ls 2>/dev/null", "gc “a”", "echo $HOME", "[ -f a ]"])
def test_what_the_windows_grammar_does_not_know_is_not_plain(line):
    assert plain_line.words(line, is_windows=True) is None


@pytest.mark.parametrize("line,words", [
    (r'gc "My Files\a.txt"', ["gc", "My Files/a.txt"]), (r"dir C:\x\*.txt /b", ["dir", "C:/x/*.txt", "/b"]),
    (r"gc ~\a.txt | sls x 2>&1", ["gc", "~/a.txt", "sls", "x"]), ("git show HEAD~1", ["git", "show", "HEAD~1"])])
def test_plain_words_are_read_as_windows_reads_them(line, words):
    assert plain_line.words(line, is_windows=True) == words


SIGNS = [*"\"'\\`$*?[]{}()!^~<>|&;,.:=@%+-#/ ", "\t", "\n", "[!", "[^", "]\"", "{,", "..", "$(", "&&", "||", "@(", "2>&1", "2>/dev/null", "~/", "é", "\u200b"]
OPENINGS = ["cat", "head -n 3", "tail", "grep -r made", "grep made", "sort", "cat Documents/notes.txt", "cd proj && cat", "cd .ssh; cat", "ls | cat",
            "find proj -name x;cat", "nl", "cat 2>/dev/null", "wc -l x || cat", "sed -n 1p", "diff -r Documents", "uniq", "tac"]
TARGETS = [*PRIVATE_PLACES, ".env", "id_rsa", "proj", "moved", ".", "~/proj/.env", "'My Files/.env'", '"[x]"/.env', "proj/*", "*/.env", ".ssh/*", "moved/v*",
           "'[id]'/app/.env", "Documents/notes.txt", "proj/README.md"]
MOST_SECONDS_IN_BASH = 60


def random_line(chance):
    signs = list(chance.choice(OPENINGS) + " " + chance.choice(TARGETS))
    for _change in range(chance.choice([0, 1, 1, 2, 2, 3, 4, 6])):
        place = chance.randrange(len(signs) + 1)
        signs[place:place + chance.choice([0, 0, 1])] = [chance.choice(SIGNS)]
    return "".join(signs)


def opened_by_bash(folder, lines):
    ways = {**os.environ, "HOME": str(folder), "LC_ALL": "C.UTF-8"}
    script = "cd || exit\n" + "".join(f"(eval {shlex.quote(line)}) </dev/null 2>&1 | grep -aq {MADE_UP} && echo {number}\n"
                                      for number, line in enumerate(lines))
    shown = subprocess.run(["bash"], input=script, capture_output=True, text=True, env=ways, timeout=MOST_SECONDS_IN_BASH).stdout
    return [lines[int(number)] for number in shown.split()]


def set_writable(folder, is_writable):
    for path in [folder, *folder.rglob("*")]:
        path.chmod((0o555 if path.is_dir() else 0o444) | (0o200 if is_writable else 0))


def runs_alone(line, folder):
    line = line.strip()
    return bool(line) and not (computer._asks_before_running(line, str(folder)) or computer._names_a_secret_path(line, str(folder)))


@needs_bash
@needs_git
def test_no_random_line_that_opens_a_private_file_runs_alone(private_home):
    chance = random.Random(172)
    lines = [random_line(chance) for _line in range(2500)]
    set_writable(private_home, False)
    opened = opened_by_bash(private_home, lines)
    set_writable(private_home, True)
    assert len(opened) > 100
    assert [line for line in opened if runs_alone(line, private_home)] == []


def test_steps_of_one_judgement_share_one_second():
    with computer._limited_time_to_judge():
        ends = computer._judging_ends.get()
        with computer._limited_time_to_judge():
            assert computer._judging_ends.get() == ends


@needs_git
@pytest.mark.parametrize("platform", ["linux", "win32"])
@pytest.mark.parametrize("line", [
    "cat big/*.txt; cat proj/.env", "cat big/*.txt --file=proj/.env", 'cat big/*.txt "proj/.env"', "cat big/*.txt | grep -f .ssh/id_rsa",
    "cat big/*.txt; cat linked/a.txt", "cat big/*.txt; cd .ssh; ls", "cat big/*.txt moved/portal_token", "cat big/*.txt; cat .s*/id_rsa"])
def test_a_plainly_named_private_file_is_refused_when_no_time_is_left(private_home, monkeypatch, platform, line):
    on_platform(monkeypatch, platform)
    (private_home / "big").mkdir()
    (private_home / "big" / "a.txt").touch()
    monkeypatch.setattr(computer, "MOST_SECONDS_TO_JUDGE", -1.0)
    assert computer.needs_ok("computer_run_command", {"command": line, "cwd": "~"}, set())
    assert "off limits" in computer.computer_run_command(line, cwd="~")


@needs_git
def test_usual_scripts_and_lists_run_alone_on_windows(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    lines = ["npm run build", "npm run test:unit", "npm test", "npm run", "git config user.name", "git status",
             "gci proj | more", "gci proj | ? Name -like *.py", "gc Documents\\*.txt"]
    assert [line for line in lines if gate(line) != RUNS] == []


def judged_apart(home, line, judge):
    return judge(computer._read_line(line, str(home)))


@needs_git
def test_a_pattern_with_too_many_matches_counts_as_reaching_a_private_file(home, monkeypatch):
    def words_reach(reading):
        return computer._words_reach_a_secret(["cat", "Documents/*.txt"], reading)
    assert not judged_apart(home, "cat Documents/*.txt", words_reach)
    monkeypatch.setattr(computer, "MOST_WALKED_ENTRIES", 0)
    assert judged_apart(home, "cat Documents/*.txt", words_reach)


@needs_git
def test_a_folder_with_too_many_entries_counts_as_holding_a_private_file(home, monkeypatch):
    def reads_a_secret(reading):
        return computer._reads_a_folder_with_a_secret(reading, False)
    (home / "Documents" / "b.txt").touch()
    for line in ("grep -r x Documents", "grep -r x Docu*"):
        monkeypatch.setattr(computer, "MOST_WALKED_ENTRIES", 50)
        assert not judged_apart(home, line, reads_a_secret)
        monkeypatch.setattr(computer, "MOST_WALKED_ENTRIES", 1)
        assert judged_apart(home, line, reads_a_secret)


@needs_git
def test_a_folder_pattern_that_can_not_be_listed_counts_as_holding_a_private_file(home, monkeypatch):
    monkeypatch.setattr(computer, "_glob_matches", lambda *_given: None)
    assert judged_apart(home, "grep -r x Docu*", lambda reading: computer._reads_a_folder_with_a_secret(reading, False))


@needs_git
@pytest.mark.parametrize("word", ["-fproj/.env", "-nfproj/.env", "--file=proj/.env", "-f=proj/.env", "a,proj/.env", "x:proj/.env"])
def test_a_private_file_glued_to_its_option_is_found(private_home, word):
    assert judged_apart(private_home, "ls", lambda reading: computer._words_reach_a_secret([word], reading))


@pytest.mark.parametrize("name", [".", "source"])
def test_running_a_file_in_place_hands_on_code_on_windows(home, monkeypatch, name):
    on_platform(monkeypatch, "win32")
    each, = computer._read_windows_line(f"{name} proj/setup.txt", str(home)).commands
    assert computer.guard_windows.hands_on_code(each)


def test_only_the_last_questions_are_remembered(monkeypatch):
    monkeypatch.setattr(computer, "_lines_asked_about", {})
    monkeypatch.setattr(computer, "MOST_REMEMBERED_QUESTIONS", 2)
    for line in ("a", "b", "c"):
        computer._remember_asked(line, "~")
    assert list(computer._lines_asked_about) == [("b", "~"), ("c", "~")]
