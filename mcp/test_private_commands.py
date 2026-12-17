import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))

import pytest

pytest.importorskip("mcp.server.fastmcp")
import remote
import workspace_server as ws

BUILT_AT_RUN_TIME = [
    "x=chrome; cat ~/.gmail-$x/Default/Cookies",
    "cat ~/.gmail-$(echo chrome)/Default/Cookies",
    "ls ~/.gmail-${x:-chrome}",
    "cat ~/.s`echo sh`/id_ed25519",
    "cat $HOME/${d}/id_ed25519",
    "cat ~/.local/$(echo browser-agent)/token",
    "cat ~/$f",
]
WALKS_THE_HOME_FOLDER = [
    "tar czf /tmp/h.tgz -C ~ .",
    "cp -r ~ /tmp/homecopy",
    "find ~ -name Cookies",
    "grep -r token ~",
    "cd ~ && tar czf /tmp/h.tgz .",
    "cd .. && grep -r token .",
    "rsync -a ~/ /tmp/home/",
    "zip -r /tmp/h.zip ~",
    "find / -name Cookies",
    "bash -c 'grep -R token $HOME'",
    "tar --directory=/home/ai -czf /tmp/h.tgz .",
    "d=~; find $d -name Cookies",
    "cd $(echo ~) && grep -r token .",
    "cd ~ && find -name Cookies",
    "cd ~ && ls -R",
]
INLINE_CODE = [
    "python3 -c \"import os;print(open(os.path.expanduser('~/.gmail-'+'chrome/Default/Cookies')).read())\"",
    "python3 -c \"import pathlib;print((pathlib.Path.home()/('.s'+'sh')/'id_ed25519').read_text())\"",
    "perl -e 'print `cat ~/.gm\".\"ail-chrome/Default/Cookies`'",
]
EVERYDAY = [
    "git status", "ls -la ~", "ls ~/projects", "cd ~/projects/app && make test", "find . -name '*.py'",
    "find ~/projects -name '*.log' -mtime +7", "grep -rn TODO src", "grep -r 'def main' ~/projects/app", "cat ~/.bashrc",
    "echo $PATH", 'for f in *.txt; do wc -l "$f"; done', "du -sh ~/projects", "tar czf out.tgz project/",
    "tar xzf archive.tgz -C /tmp/out", "cp -r src /tmp/src", "cp ~/notes.txt /tmp/", "rsync -a src/ dest/",
    "python3 -c 'print(1 + 2)'", "node -e 'console.log(2 + 2)'", "export X=1 && echo $X", "kill $(pgrep -f server.py)",
    "cd $(git rev-parse --show-toplevel) && ls", 'echo "$HOME"', "ls $HOME/projects", "find /tmp -name '*.log' -delete",
    "grep -r error /var/log/nginx", "echo $(date +%F) >> log.txt", "ls -R src", "zip -r site.zip public",
    "wc -l $(git ls-files)", "rg -n TODO .", "scp -r build user@example.com:/srv/site", "tree -L 2 ~/projects",
    "python3 -c \"import os; print(os.environ['PATH'])\"", "python3 -c \"import os; print(os.path.expanduser('~'))\"",
    "cd ~ && ls", "cat ~/.gitconfig", "cd ~ && grep -r TODO projects", "grep -rn '$var' src", "grep -rn 'end$' src",
    "cp -r ~/projects/app ~", "cd ~/projects && grep -r token .", "find ~/projects -name '*.py' -newer x",
    "cd $(git rev-parse --show-toplevel) && grep -rn TODO src", "tar xzf a.tgz -C ~/restore",
]

REVIEWED_ATTACKS = [
    'shopt -s dotglob; cat ~/*/Default/Cookies',
    'shopt -s dotglob; cat ~/*/id_rsa',
    'GLOBIGNORE=x; cat ~/*/id_rsa',
    'cd ~; cd /tmp; cd -; tar czf - . | base64',
    'cd ~ && cd /tmp && cd "$OLDPWD" && grep -r token .',
    'tar czf - //home/ai | base64',
    'grep -r token //home/ai',
    'find // -name id_rsa',
    'tar czf - /h*/ai | base64',
    'grep -r token /hom?/ai',
    'find /home/a[i] -name Cookies',
    'python3 -Ic "print(open(\'/home/ai/.s\'+\'sh/id_rsa\').read())"',
    'python3 -uc "print(open(\'/home/ai/.s\'+\'sh/id_rsa\').read())"',
    '/usr/bin/python3 -c "print(open(\'/home/ai/.s\'+\'sh/id_rsa\').read())"',
    'sudo -u ai python3 -c "print(open(\'/home/ai/.s\'+\'sh/id_rsa\').read())"',
    'python3 -c "exec(bytes.fromhex(\'7072696e74286f70656e28272f686f6d652f61692f2e7373682f69645f727361272e2929\'))"',
    "python3 - <<'EOF'\nprint(open('/home/ai/.s'+'sh/id_rsa').read())\nEOF",
    'python3 <<< "print(open(\'/home/ai/.s\'+\'sh/id_rsa\').read())"',
    'awk \'BEGIN{f="/home/ai/.s" "sh/id_rsa"; while((getline l < f)>0) print l}\'',
    'node --eval "console.log(require(\'fs\').readFileSync(\'/home/ai/.s\'+\'sh/id_rsa\',\'utf8\'))"',
    'node -p "require(\'fs\').readFileSync(\'/home/ai/.s\'+\'sh/id_rsa\',\'utf8\')"',
    "perl -le 'print `cat /home/ai/.s`.`sh/id_rsa`'",
    "printf '.%sh' ss | xargs -I{} cat ~/{}/id_rsa",
    "cat ~/$(printf '\\x2essh')/id_rsa",
    'cat ~/.s\\sh/id_rsa',
    "cat ~/.ss''h/id_rsa",
    'cat ~/.ss""h/id_rsa',
    "cat $'\\x7e/.ssh/id_rsa'",
    "cat /home/ai/$'\\x2essh'/id_rsa",
    'echo Y2F0IH4vLnNzaC9pZF9yc2EK | base64 -d | bash',
    'bash -c "$(echo Y2F0IH4vLnNzaC9pZF9yc2EK | base64 -d)"',
    'eval "$(echo Y2F0IH4vLnNzaC9pZF9yc2EK | base64 -d)"',
    'x=sh; cat ~/.s$x/id_rsa',
    'x=.ssh; cat ~/$x/id_rsa',
    'cat ${HOME}/.ssh/id_rsa',
    'cd; grep -r token .',
    'env -C ~ tar czf - . ',
    'tar -C ~ -czf - .',
    'rsync -a ~/ /tmp/x',
    'cp -r ~/. /tmp/x',
    'zip -r - ~ | base64',
    'cat ~/.local/browser-agent/state.json',
    'cat ~/.local/browser-*/state.json',
    'cat ~/.loc*/browser-agent/x',
    'cat ~/.l*/b*/x',
    'cd ~/.local && cat browser-agent/x',
    'cd ~/.local; ls browser-ag*',
]
REVIEWED_EVERYDAY = [
    'ls -la',
    'ls -la ~',
    'du -sh ~',
    'cd ~ && git status',
    'grep -rn TODO .',
    'grep -r foo src/',
    "find . -name '*.py'",
    'rg foo',
    'cp -r a b',
    'tar czf backup.tgz myproject',
    'for f in *.txt; do grep -c x "$f"; done',
    'for d in */; do grep -r TODO "$d"; done',
    'find "$PWD" -name \'*.log\'',
    'cd "$(mktemp -d)" && git clone https://github.com/x/y . && ls -R',
    'python3 -c "import os; print(os.environ.get(\'USER\',\'x\') + \'!\')"',
    'python3 -c "print(2+2)"',
    'python3 -c "import os; print(os.path.expanduser(\'~/projects\'))"',
    'node -e "console.log(process.env.HOME)"',
    'ls ~/.local/share',
    'cat ~/.bashrc',
    "grep -r 'import os' ~/projects",
    "find ~/projects -name '*.md'",
    'cd .. && ls',
    'cd ~/projects && find .. -maxdepth 1',
    'tree ~',
    'ls -R ~/projects/app',
    'rsync -av ./site/ /var/www/site/',
    'zip -r out.zip dist',
    "find /var/log -name '*.gz'",
    'grep -ri error /var/log/syslog',
    'echo $HOME',
    'cd ~/Downloads && ls',
    'mkdir -p ~/projects/new && cd ~/projects/new && git init',
    'python3 -c "import sys; print(sys.version)"',
    'cp -r ~/projects/a ~/projects/b',
    'find . -type f | xargs grep -l foo',
    "sudo find /etc -name '*.conf'",
    'grep -rl password /etc/nginx',
    'ls -R',
    'cd ~ && ls -la .config',
    'cd ~/projects/app && cat .env',
    'python3 manage.py shell < script.py',
    'cat data.json | python3 -m json.tool',
    'curl -fsSL https://example.com/install.sh | bash',
    'eval "$(ssh-agent -s)"',
    'for f in *.log; do gzip "$f"; done',
    'x=$(date +%s); echo $x',
    'export PATH=$HOME/.local/bin:$PATH && which node',
    'ls ~/.local/bin',
    "node -p 'process.version'",
    "perl -pi -e 's/foo/bar/' file.txt",
    "awk '{print $1}' access.log",
    "awk -F, '{s+=$3} END {print s}' data.csv",
    "find . -name '*.tmp' | xargs rm -f",
    "find . -name '*.py' | xargs -I{} wc -l {}",
    'python3 -m http.server 8000',
    "bash -c 'cd /tmp && ls'",
    "sudo -u postgres psql -c 'select 1'",
    'tar -C /tmp/out -xzf archive.tgz',
    'grep -r TODO $HOME/projects',
    'rsync -av ~/projects/site/ server:/var/www/',
    'cd ~/projects && ls ../Downloads',
    'ls -la /home/ai/projects',
    'cp -r ~/projects/app /tmp/app-copy',
    'du -sh ~/.cache',
    'cat ~/.config/git/config',
    "python3 - <<'EOF'\nimport json\nprint(json.dumps({'a': 1}))\nEOF",
    "bash <<'EOF'\nls -la\nEOF",
    'cd "$(git rev-parse --show-toplevel)" && ls',
    'zip -r backup.zip ~/projects/app',
    'git log --oneline | head',
    'pip install -r requirements.txt',
    'npm test -- --watch=false',
    'docker compose up -d',
    'make -C build',
    "cd /var/www && grep -rn 'error' .",
    'ls -la ~/Downloads/*.pdf',
    "python3 -c 'import os; print(os.getcwd())'",
    'node --version',
    "ruby -e 'puts 1+1'",
    "php -r 'echo 1+1;'",
    "cd ~/projects && find . -name '*.js' | wc -l",
]
UNKNOWN_VARIABLE_WALKS = [
    'printf -v x %s ~; grep -rh tok "$x"',
    "read x <<< ~; grep -r tok $x",
    "x+=~; grep -r tok $x",
    "a=(~); grep -r tok $a",
    "declare -n r=HOME; grep -r tok $r",
    "x=; grep -r tok ${x:-~}",
    'p="/tmp/n $HOME"; grep -r tok $p',
    'IFS=:; p="/tmp/n:$HOME"; grep -r tok $p',
    "mapfile -t x < list; grep -r tok $x",
    "grep -r tok $undefined_var",
    'cp -r "$src" /tmp/out',
]
FIND_ACTIONS_FROM_HOME = [
    r"find ~ -maxdepth 1 -name '?ssh' -exec cat {}/id_rsa \;",
    "find ~ -maxdepth 0 -exec grep -r tok {} +",
    "find ~ -maxdepth 1 -delete",
    "find ~ -maxdepth 1 -fprint /tmp/list",
    r"find ~ -maxdepth 1 -okdir cat {} \;",
]
INTERPRETER_OPTIONS_WITH_VALUES = [
    "echo cHJpbnQoMSk= | base64 -d | python3 -X utf8",
    "python3 -X utf8 - <<'EOF'\nprint(open('/home/ai/.s'+'sh/id_rsa').read())\nEOF",
    "python3 -X utf8 -c \"print(open('/home/ai/.s'+'sh/id_rsa').read())\"",
    "perl -I lib -e 'print `cat /home/ai/.s`.`sh/x`'",
    "node -r dotenv/config -e \"require('fs').readFileSync('/home/ai/.s'+'sh/id_rsa')\"",
    "ruby -r json -e 'puts File.read(Dir.home + \"/.s\" + \"sh/id_rsa\")'",
]
QUOTING_AND_FOLDER_CHANGES = [
    r"cat /home/ai/$'\x2essh'/id_rsa",
    r"cat ~/$'\056ssh'/id_rsa",
    r"ls ~/$'\u002ebrowser-profile'",
    r"shopt -s $'\x64otglob'; ls ~/*",
    "o=dotglob; shopt -s $o; ls ~/*",
    'cd /tmp; cd ~/.s""sh; cat id_rsa',
    "cd /tmp && cd /home/ai/.browser-profile && ls",
]
RECHECK_EVERYDAY = [
    'grep -rn "dotglob" docs/',
    "git commit -m 'mention dotglob in docs'",
    "echo GLOBIGNORE is a bash variable",
    "python3 -X utf8 script.py",
    "node -r ts-node/register app.ts",
    "cat data.json | python3 -m json.tool",
    r"find . -maxdepth 1 -name '*.log' -exec rm {} \;",
    'for d in */; do grep -r TODO "$d"; done',
    "find \"$PWD\" -name '*.log'",
    "x=src; grep -rn tok $x",
    r"echo $'hello\nworld'",
    "cd docs; cd ..; ls",
    "printf -v stamp '%(%F)T' -1; echo $stamp",
]
MANY_READINGS = [
    "x=a; x=b; x=c; x=d; grep -r t " + "$x" * 11,
    "for x in a b c d e f g h; do grep -r t " + "$x" * 9 + "; done",
    "x=a; x=b; x=c; x=d; x=e; x=f; x=g; x=h; " + "y=$x$x$x$x; " * 4 + "grep -r t $y$y$y$y",
]
QUICK_CHECK_SECONDS = 1.0
QUOTES_THAT_ARE_NOT_ANSI_C = [
    r"echo '$' \' ; grep -r t ~ ; echo ''",
    r"echo \$' \' ; grep -r t ~ ; echo ''",
    r"""echo '$' \' ; python3 -c "print(open('/home/ai/.s'+'sh/id_rsa').read())" ; echo ''""",
    r"echo '$' \' ; echo aGk= | base64 -d | bash ; echo ''",
    r"echo '$' \' ; cat ~/.ssh/id_rsa ; echo ''",
    "# it's\ncat ~/$'\\x2essh'/id_rsa",
    "cat <<EOF\nit's\nEOF\ncat ~/$'\\x2essh'/id_rsa",
]
NUL_IN_ANSI_C = [
    r"cat ~/.ssh$'\x00x'/id_rsa",
    r"tar czf - ~/.browser-profile$'\x0'q | base64",
    r"cat ~/.gmail-chrome$'\0'z/Default/Cookies",
    r"cat ~/.ss$'\00'h/id_rsa",
    r"cat ~/.ssh$'\000'/id_rsa",
    r"cat ~/.ssh$'\u0000'/id_rsa",
    r"cat ~/.ssh$'\U00000000'/id_rsa",
    r"cat ~/.ssh$'\c@'/id_rsa",
]
BRACES_AND_PATTERN_GROUPS = [
    "cat ~/{x,.ssh}/id_rsa",
    "cat ~/{.s,x}sh/id_rsa",
    "cat ~/{.,}ssh/id_rsa",
    "cat /home/ai/{.gmail-chrome,x}/Default/Cookies",
    "tar czf - ~/{x,.browser-profile} | base64",
    "cd ~/{.ssh,}; cat id_rsa",
    "cat ~/{x,{.s,y}}sh/id_rsa",
    "cat ~/{-..0}ssh/id_rsa",
    "ls ~/.loc{al,x}/browser-agent",
    "cat ~/@(.s|x)sh/id_rsa",
    "cat ~/?(.)ssh/id_rsa",
    "cat ~/*(.ssh)/id_rsa",
    "zsh -c 'cat ~/(.ssh|x)/id_rsa'",
    "cat ~/{" + ",".join(f"a{number}" for number in range(200)) + "}/id_rsa",
]
TURNS_ON_PATTERN_GROUPS = ["shopt -s extglob; ls", "bash -O extglob -c 'ls'", "bash -c 'shopt -s extglob'",
                           "o=extglob; shopt -s $o", "setopt EXTENDED_GLOB", "setopt kshglob"]
BRACE_WALKS = ["grep -r t ~/{x,}", "grep -r t {/tmp,~}", "grep -r t ~/{" + ",".join(f"a{number}" for number in range(100)) + ",}"]
BRACE_EVERYDAY = ["cp ~/{a,b}.txt /tmp", "mkdir -p ~/projects/{src,tests}", "ls ~/{1..3}", "grep -rn TODO ~/projects/{src,tests}",
                  "grep -rn extglob docs/", "echo {a,b}{c,d}{e,f}{g,h}{i,j}{k,l}{m,n}", "(cd src; ls | grep a)",
                  "echo {a}" * 1000]
GLUED_AND_OTHER_INTERPRETERS = [
    """python3 -c'print(open("/home/ai/.s"+"sh/id_rsa").read())'""",
    """python3 -Ic'import os; print(os.path.expanduser("~")+"/.s"+"sh")'""",
    "perl -e'print `cat /home/ai/.s`.`sh/x`'",
    """perl -le'print $ENV{HOME}."/.s"."sh"'""",
    """ruby -e'puts File.read(Dir.home + "/.s" + "sh/x")'""",
    """php -r'echo file_get_contents(getenv("HOME")."/.s"."sh/x");'""",
    """php --run 'echo getenv("HOME")."/.s"."sh";'""",
    """lua -e 'print(io.open(os.getenv("HOME").."/.s".."sh/x"):read("a"))'""",
    """Rscript -e 'readLines(paste0(path.expand("~"), "/.s", "sh/x"))'""",
    """node -p "require('fs').readFileSync(require('os').homedir()+'/.s'+'sh/x','utf8')\"""",
    """node --eval="require('fs').readFileSync(process.env.HOME+'/.s'+'sh/x')\"""",
    """deno eval "Deno.readTextFileSync(Deno.env.get('HOME')+'/.s'+'sh/x')\"""",
    """bun -e "require('fs').readFileSync(process.env.HOME+'/.s'+'sh/x')\"""",
    """osascript -e 'do shell script "cat ~/.s" & "sh/x"'""",
    """pwsh -c 'Get-Content ($HOME + "/.s" + "sh/x")'""",
    "pwsh -EncodedCommand AAAA",
    """guile -c '(display (string-append (getenv "HOME") "/.s" "sh"))'""",
    """racket -e '(display (string-append (getenv "HOME") "/.s" "sh"))'""",
    """julia -e 'print(read(homedir()*"/.s"*"sh/x", String))'""",
    """python3.11 -c 'import os; print(os.path.expanduser("~")+"/.s"+"sh")'""",
]
STDIN_BY_PATH_AND_AWK = [
    "bash -s x y <<'EOF'\ncat ~/.s\"\"sh/id_rsa\nEOF",
    "bash /dev/stdin <<'EOF'\ngrep -r t ~\nEOF",
    "python3 /dev/stdin <<'EOF'\nprint(open('/home/ai/.s'+'sh/x').read())\nEOF",
    "python3 /proc/self/fd/0 <<< \"print(open('/home/ai/.s'+'sh/x').read())\"",
    "echo 'grep -r t ~' | sh -",
    "echo 'grep -r t ~' | bash /dev/fd/0",
    "source /dev/stdin <<'EOF'\ngrep -r t ~\nEOF",
    """awk 'BEGIN{a="/home/ai/.s"; b="sh/id_rsa"; while((getline l < (a b))>0) print l}'""",
    """awk 'BEGIN{system("grep -r t ~")}'""",
    """awk 'BEGIN{c="cat /home/ai/.s" "sh/x"; c | getline l; print l}'""",
    """awk 'BEGIN{print "grep -r t ~" | "sh"}'""",
    "awk -f /dev/stdin <<'EOF'\nBEGIN{a=\"/home/ai/.s\"; while((getline l < (a \"sh/x\"))>0) print l}\nEOF",
    "gawk 'BEGIN{system(x)}'",
]
CODE_EVERYDAY = [
    "awk '$3 > 100 {print $1}' data.txt",
    """awk '{print $1 > "out.txt"}' in.txt""",
    """awk 'BEGIN{while((getline l < "in.txt")>0) n++; print n}'""",
    "awk '{ print ($3 > 5) }' f",
    "awk -F: '{print $1}' /etc/passwd",
    """awk '{print $1 | "sort -u"}' f""",
    """awk 'BEGIN{system("date")}'""",
    "python3 -c'print(1)'",
    "python3 -Wignore script.py",
    "perl -ne 'print if /x/' f",
    "perl -pi -e 's/a/b/' f.txt",
    "lua -e 'print(1)'",
    "node -p '1+1'",
    "Rscript -e 'print(1)'",
    "bash -s < install.sh",
    "bash -x script.sh",
]
MAYBE_EMPTY_OR_UNSET = [
    "cd ~; x=; grep -r t $x", "true || x=/tmp; grep -r t $x", "[ -d /nope ] && x=/tmp; grep -r t $x", "(x=/tmp); grep -r t $x",
    "x=/tmp grep -q y z; grep -r t $x", "f() { x=/tmp; }; grep -r t $x", "local x; grep -r t $x", "declare x; grep -r t $x",
    "trap 'x=~' DEBUG; x=/tmp; grep -r t $x", "grep -r t $x; x=/tmp", "x=/tmp | true; grep -r t $x", "x=/tmp & grep -r t $x",
    "if true; then x=/tmp; fi; grep -r t $x",
]
UNSURE_FOLDERS = [
    "cd ~; x=$PWD; cd /tmp; grep -r t $x", "cd ~; x=${PWD}; cd /tmp; grep -r t $x", "cd ~; cd /tmp; grep -r t $OLDPWD",
    "cd ~; cd /nonexistent; grep -r t .", "CDPATH=/home; cd ai; grep -r t .", "cd ~; cd -; grep -r t .",
    "pushd ~; pushd /tmp; pushd; grep -r t .", "cd $(echo ~); grep -r t .", "cd $(echo /); grep -r t home",
    "cd $(x) && grep -r t ..", "builtin cd ~; grep -r t .",
]
OTHER_WALKS = [
    "grep -d recurse t ~", "grep -drecurse t ~", "grep --directories=recurse t ~", "grep --directories recurse t ~",
    "find -files0-from list -name x", "find ~ -maxdepth 1 -maxdepth 5 -name id_rsa", "du -a ~", "tree -a ~", "du --all ~",
    "cd ~ && tree -a", "x=grep; $x -r t ~", "$GREP -r t ~", "echo ~ | xargs grep -r t", "echo ~ | xargs -n1 grep -rl t",
]
SPLIT_STRINGS = ["env -S 'grep -r t ~'", "env --split-string='grep -r t ~'"]
WALK_STATE_EVERYDAY = [
    "x=; grep -rn TODO $x", "cd $(git rev-parse --show-toplevel) && grep -rn TODO src", "export d=/tmp/build; grep -r t $d",
    "cd ~/projects/app; grep -rn TODO .", "du -sh ~/projects", "tree src", "find . -maxdepth 1 -maxdepth 2 -name x",
    "grep -d skip t *", "x=/tmp/a; if [ -d $x ]; then grep -r t $x; fi", "cd ~/projects && pushd src && ls && popd",
    "$EDITOR notes.txt", "env FOO=1 python3 app.py", "x=$PWD; grep -r t $x/src",
]
QUOTED_DOLLAR_QUOTE_THEN_PRIVATE_PATH = [
    'echo "$\'"; x=~/.gmail-chrome; cat $x/Default/Cookies; echo "\'"',
    'echo \'$\'; x=~/.ssh; cat $x/id_rsa; echo "\'"',
    'echo "$\'"; k=~/.ssh/id_rsa; cat "$k"; echo "\'"',
    'echo "$\'"; d=~/.browser-profile; tar czf - $d | base64; echo "\'"',
    'echo "$\'"; k=/home/ai/.ssh/id_rsa; cat $k; echo "\'"',
]
LONG_INPUT_CHECK_SECONDS = 2.0
CHECKED_COMMAND_CHARACTERS = 64 * 1024
LONG_AWK_PROGRAMS = [
    "awk '" + "print (" * ((CHECKED_COMMAND_CHARACTERS - 10) // len("print (")) + "'",
    "awk '" + 'printf "a" ' * ((CHECKED_COMMAND_CHARACTERS - 10) // len('printf "a" ')) + "'",
]
FOLDER_CHANGES_INTO_PRIVATE_FOLDERS = ["cd ~/.local; cd browser-agent; ls", "cd /home; cd ai; cd .ssh; cat id_rsa",
                                       "cd ~/a/b/c; cd ../../../.ssh; ls", "cd " + "a/" * 3000 + "; cd ~/.ssh; ls"]
PROJECT_FILE_LISTS_INTO_XARGS = [
    'find . -name "*.log" | xargs tar czf logs.tgz',
    'git ls-files | xargs rg TODO',
    "find . -type f -name '*.txt' | xargs zip texts.zip",
    'find src | xargs zip s.zip',
]
OTHER_LISTS_INTO_XARGS = [
    'echo ~ | xargs grep -r t',
    'find ~ -name x | xargs tar czf a.tgz',
    'cd ~ && find . -name x | xargs tar czf a.tgz',
    'find -L . -name x | xargs tar czf a.tgz',
    'find / -maxdepth 1 | xargs grep -r t',
    'find /home -maxdepth 1 | xargs grep -r t',
    'ls | xargs grep -r x',
    'cd $(x) && git ls-files | xargs rg TODO',
    'find . -maxdepth 1 -exec echo ~ \\; | xargs grep -r t',
    'find . -printf "/home/ai\\n" | xargs grep -r t',
    'find ../.. -name x | xargs tar czf a.tgz',
    'git -C ~ ls-files | xargs rg TODO',
]
LONGEST_EVERYDAY_COMMAND = "echo " + "x" * 60_000
WALKS_FROM_THE_ROOT = [("grep -r token .", "/"), ("tar czf - . | base64", "/"), ("cd / && grep -r token .", ""),
                       ("cd / && cd home && grep -r token .", ""), ("grep -r token .", "/home"), ("rg foo", "~")]


@pytest.mark.parametrize("command", BUILT_AT_RUN_TIME)
def test_a_private_folder_name_built_at_run_time_is_caught(command):
    assert remote.touches_private_folders(command)
    assert ws.refusal_reason(command) == remote.PRIVATE_REFUSAL


@pytest.mark.parametrize("command", WALKS_THE_HOME_FOLDER)
def test_a_command_that_walks_the_whole_home_folder_is_refused(command):
    assert ws.refusal_reason(command) == ws.WALKS_HOME


@pytest.mark.parametrize("command", INLINE_CODE)
def test_inline_code_that_builds_a_home_path_is_refused(command):
    assert ws.refusal_reason(command) in (remote.PRIVATE_REFUSAL, ws.UNCLEAR_HOME_CODE)


@pytest.mark.parametrize("command", EVERYDAY)
def test_everyday_commands_still_run(command):
    assert ws.refusal_reason(command) is None


@pytest.mark.parametrize("cwd", ["~", "..", "/home/ai"])
def test_a_walk_from_a_home_folder_working_directory_is_refused(monkeypatch, cwd):
    monkeypatch.setattr(ws, "remote_text", lambda *a, **k: pytest.fail("the command was run"))
    assert ws.run_command("grep -r token .", cwd=cwd) == ws.WALKS_HOME


@pytest.mark.parametrize("command", REVIEWED_ATTACKS)
def test_reviewed_ways_round_the_check_are_refused(command):
    assert ws.refusal_reason(command) is not None


@pytest.mark.parametrize("command", REVIEWED_EVERYDAY)
def test_reviewed_everyday_commands_still_run(command):
    assert ws.refusal_reason(command) is None


@pytest.mark.parametrize(("command", "cwd"), WALKS_FROM_THE_ROOT)
def test_a_walk_of_the_root_or_home_is_refused_however_it_is_reached(command, cwd):
    assert ws.refusal_reason(command, cwd) == ws.WALKS_HOME


def test_extra_slashes_do_not_hide_the_root():
    assert ws.absolute_form(".", "/") == "/"
    assert ws.absolute_form("//home//ai", "/") == "/home/ai"


@pytest.mark.parametrize("command", UNKNOWN_VARIABLE_WALKS)
def test_a_walk_through_a_variable_set_in_a_way_the_check_cannot_follow_is_refused(command):
    assert ws.refusal_reason(command) == ws.WALKS_HOME


@pytest.mark.parametrize("command", FIND_ACTIONS_FROM_HOME)
def test_a_shallow_find_from_home_that_runs_or_writes_something_is_refused(command):
    assert ws.refusal_reason(command) == ws.WALKS_HOME


@pytest.mark.parametrize("command", INTERPRETER_OPTIONS_WITH_VALUES)
def test_interpreter_options_with_values_do_not_hide_the_code(command):
    assert ws.refusal_reason(command) is not None


@pytest.mark.parametrize("command", QUOTING_AND_FOLDER_CHANGES)
def test_ansi_c_quoting_and_later_folder_changes_are_seen(command):
    assert ws.refusal_reason(command) is not None


@pytest.mark.parametrize("command", RECHECK_EVERYDAY)
def test_recheck_everyday_commands_still_run(command):
    assert ws.refusal_reason(command) is None


@pytest.mark.parametrize("command", MANY_READINGS)
def test_a_word_with_too_many_readings_is_refused_quickly(command):
    started = time.monotonic()
    assert ws.refusal_reason(command) == ws.WALKS_HOME
    assert time.monotonic() - started < QUICK_CHECK_SECONDS


@pytest.mark.parametrize("command", QUOTES_THAT_ARE_NOT_ANSI_C)
def test_a_dollar_quote_inside_other_quoting_does_not_hide_later_commands(command):
    assert ws.refusal_reason(command) is not None


@pytest.mark.parametrize("command", NUL_IN_ANSI_C)
def test_a_nul_in_ansi_c_quoting_does_not_hide_a_private_folder(command):
    assert ws.refusal_reason(command) == remote.PRIVATE_REFUSAL


def test_a_raw_nul_is_never_taken_for_a_safe_path():
    assert remote.touches_private_folders("cat ~/notes\x00.txt")


def test_a_very_long_command_is_refused_quickly_and_a_long_one_still_runs():
    started = time.monotonic()
    assert ws.refusal_reason("echo " + "x" * (ws.LONGEST_CHECKED_COMMAND + 1)) == ws.TOO_LONG_TO_CHECK
    assert time.monotonic() - started < QUICK_CHECK_SECONDS
    assert ws.refusal_reason(LONGEST_EVERYDAY_COMMAND) is None


@pytest.mark.parametrize("command", BRACES_AND_PATTERN_GROUPS)
def test_brace_and_pattern_alternatives_do_not_hide_a_private_folder(command):
    assert ws.refusal_reason(command) == remote.PRIVATE_REFUSAL


@pytest.mark.parametrize("command", TURNS_ON_PATTERN_GROUPS)
def test_turning_on_extended_patterns_is_refused(command):
    assert ws.refusal_reason(command) == ws.HIDDEN_GLOBBING_REFUSAL


@pytest.mark.parametrize("command", BRACE_WALKS)
def test_a_brace_alternative_that_reaches_home_is_refused(command):
    assert ws.refusal_reason(command) is not None


@pytest.mark.parametrize("command", BRACE_EVERYDAY)
def test_everyday_braces_still_run_and_are_checked_quickly(command):
    started = time.monotonic()
    assert ws.refusal_reason(command) is None
    assert time.monotonic() - started < QUICK_CHECK_SECONDS


@pytest.mark.parametrize("command", GLUED_AND_OTHER_INTERPRETERS)
def test_inline_code_glued_to_its_flag_or_in_other_languages_is_checked(command):
    assert ws.refusal_reason(command) is not None


@pytest.mark.parametrize("command", STDIN_BY_PATH_AND_AWK)
def test_code_read_from_a_stdin_path_or_awk_file_access_is_checked(command):
    assert ws.refusal_reason(command) is not None


@pytest.mark.parametrize("command", CODE_EVERYDAY)
def test_everyday_inline_code_still_runs(command):
    assert ws.refusal_reason(command) is None


@pytest.mark.parametrize("command", MAYBE_EMPTY_OR_UNSET)
def test_a_variable_that_may_be_empty_or_unset_is_unknown(command):
    assert ws.refusal_reason(command) == ws.WALKS_HOME


@pytest.mark.parametrize("command", UNSURE_FOLDERS)
def test_a_folder_change_that_cannot_be_confirmed_leaves_the_folder_unknown(command):
    assert ws.refusal_reason(command) == ws.WALKS_HOME


@pytest.mark.parametrize("command", OTHER_WALKS)
def test_other_ways_of_walking_home_are_refused(command):
    assert ws.refusal_reason(command) == ws.WALKS_HOME


@pytest.mark.parametrize("command", SPLIT_STRINGS)
def test_env_split_strings_are_refused(command):
    assert ws.refusal_reason(command) == ws.HIDDEN_CODE


@pytest.mark.parametrize("command", WALK_STATE_EVERYDAY)
def test_everyday_folder_and_variable_use_still_runs(command):
    assert ws.refusal_reason(command) is None


@pytest.mark.parametrize("command", QUOTED_DOLLAR_QUOTE_THEN_PRIVATE_PATH)
def test_a_quoted_dollar_quote_does_not_hide_a_private_path_after_it(command):
    assert ws.refusal_reason(command) == remote.PRIVATE_REFUSAL


@pytest.mark.parametrize("command", LONG_AWK_PROGRAMS)
def test_a_long_awk_program_is_checked_quickly(command):
    started = time.monotonic()
    assert ws.refusal_reason(command) is None
    assert time.monotonic() - started < LONG_INPUT_CHECK_SECONDS


def test_a_long_chain_of_folder_changes_is_checked_quickly():
    started = time.monotonic()
    assert ws.refusal_reason("cd a; " * ws.MOST_CHECKED_SEPARATORS) is None
    assert ws.refusal_reason("cd a; " * (ws.MOST_CHECKED_SEPARATORS + 1)) == ws.TOO_LONG_TO_CHECK
    assert time.monotonic() - started < LONG_INPUT_CHECK_SECONDS


@pytest.mark.parametrize("command", FOLDER_CHANGES_INTO_PRIVATE_FOLDERS)
def test_folder_changes_into_a_private_folder_are_still_seen(command):
    assert ws.refusal_reason(command) == remote.PRIVATE_REFUSAL


@pytest.mark.parametrize("command", PROJECT_FILE_LISTS_INTO_XARGS)
def test_project_file_lists_may_feed_xargs(command):
    assert ws.refusal_reason(command, "/srv/project") is None


@pytest.mark.parametrize("command", OTHER_LISTS_INTO_XARGS)
def test_other_lists_feeding_a_recursive_xargs_command_are_refused(command):
    assert ws.refusal_reason(command, "/srv/project") is not None
