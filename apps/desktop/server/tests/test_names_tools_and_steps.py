import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conftest import say_yes_to
from process.tools import computer, private_names, project_tools
from test_commands_that_show_secrets import BOTH_PLATFORMS, asks, lines_in, write_scripts
from test_private_files_in_commands import git, home, needs_git, on_platform, repository



@pytest.fixture(autouse=True)
def they_said_yes_to_these_projects(home, projects_count_as_unchanged):
    say_yes_to(home / "app", home / "proj")


PRIVATE_NAMES = """.env .env.local prod.env .envrc .npmrc .yarnrc.yml .pypirc .netrc _netrc .pgpass .git-credentials .my.cnf .htpasswd .dockercfg
server.key cert.pem a.p12 a.pfx a.p8 a.ppk a.jks a.keystore a.kdbx a.ovpn prod.tfvars terraform.tfstate key.properties id_rsa id_ed25519 id_work id_github.com
id_rsa.bak server.key.old credentials credentials.json aws-credentials.csv secrets.yml secrets.json secrets.py secret.yaml client_secret_1.json
service-account.json service-account-prod.json my_service_account.json kubeconfig .aws/config .ssh/config .gnupg/x .kube/config .docker/config.json
secrets/db.txt .NPMRC Server.KEY Credentials.JSON .Aws/Config ID_ED25519""".split()
PUBLIC_NAMES = """id_ed25519.pub server.crt ca.cer keyboard.md secretary.py monkey.keyframes.css tokenizer.py .env.example example.env monkey.js environment.ts
credentials.ts credential_store.py keys.md keystore.py config.json auth.json id_map.py id_ID.json id_card.jpg id_rsa_test.go slides.key
Q3-pitch.key secrets.ts secrets.go secrets.test.ts src/secrets/index.ts""".split()
OLD_COPIES = """server.key~ server.key.1 server.key-2 id_rsa.old.bak cert.p12.bak id_rsa.txt prod.env.bak credentials~ secrets.prod.yml secrets.local
id_rsa.BAK .env_prod terraform.tfstate.backup""".split()
LONGEST_NAME = 10_000
SLOWEST_LOOK_AT_A_NAME = 0.2
AWKWARD_PIECES = """1 .1 .bak bak old. ~ .~ _ - . .env env. .key key. id_ credentials secret secrets. service account service-account client_secret .json
firebase-adminsdk .bak1 -old_1 a1 \u00e9 x=/ /""".split()
AWKWARD_FRAMES = ["{}", "report.key{}x.txt", ".env{}", "id_{}", "secrets.{}!", "{}.json", "server.key{}", "credentials{}x"]
READS = ["cat {}", "head -3 {}", "grep A {}", "sort {}", "base64 {}", "diff README.md {}", "cat README.md {}", "git blame {}", "git show HEAD:{}", "git diff {}",
         "git log -p -- {}", "cp {} b"]
READS_ON_WINDOWS = ["gc {}", "type {}", "Get-Content {}", "Get-Content -Path {}", "sls A {}", "findstr A {}", "Format-Hex {}", "more {}", "gc {}.", "gc .\\{}", "copy {} b",
                    "gc {}:s"]
SEARCHES = ["grep -r A .", "rg A", "diff -r . ../proj", "git show", "git grep A", "git log -p"]
SEARCHES_ON_WINDOWS = ["sls A *", "gci -Recurse | sls A", "gci -Force | gc", "git show"]


@needs_git
@BOTH_PLATFORMS
@pytest.mark.parametrize("name", PRIVATE_NAMES)
def test_whatever_reads_a_private_file_asks(home, monkeypatch, platform, name):
    on_platform(monkeypatch, platform)
    repository(home / "app", {"README.md": "x\n", name: "A=1\n"})
    reads, searches = (READS, SEARCHES) if platform == "linux" else (READS_ON_WINDOWS, SEARCHES_ON_WINDOWS)
    written = name if platform == "linux" else name.replace("/", "\\")
    assert lines_in("~/app", False, "\n".join([*(each.format(written) for each in reads), *searches])) == []
    assert lines_in("~/app", True, "cat README.md\ngit status\ngit show HEAD:README.md") == []


@needs_git
@BOTH_PLATFORMS
def test_public_counterparts_and_ordinary_names_stay_free(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    repository(home / "app", {name: "x\n" for name in ["README.md", *PUBLIC_NAMES]})
    reads, searches = (READS[:-1], SEARCHES[:2]) if platform == "linux" else (["gc {}", "type {}", "sls A {}"], ["gci -Recurse", "git show"])
    for name in PUBLIC_NAMES:
        assert lines_in("~/app", True, "\n".join(each.format(name) for each in reads)) == []
    assert lines_in("~/app", True, "\n".join([*searches, "git grep A", "git log -p"])) == []


@pytest.mark.parametrize("frame", AWKWARD_FRAMES)
def test_the_time_to_judge_a_name_grows_only_with_its_length(frame):
    for piece in AWKWARD_PIECES:
        name = frame.format((piece * LONGEST_NAME)[:LONGEST_NAME])
        started = time.perf_counter()
        private_names.is_private(name)
        assert time.perf_counter() - started < SLOWEST_LOOK_AT_A_NAME, (frame, piece)


def test_an_old_copy_of_a_private_file_is_private_too():
    assert [name for name in OLD_COPIES if not private_names.is_private(name)] == []


@BOTH_PLATFORMS
def test_a_keynote_file_is_no_key_whatever_its_name(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(home, {})
    (home / "app" / "review.key").write_bytes(b"PK\x03\x04 made up")
    (home / "app" / "server.key").write_text("made up\n")
    assert not asks("rg A review.key", "~/app") and asks("rg A server.key", "~/app")


@needs_git
def test_a_private_file_only_an_older_version_holds_asks_by_name(home):
    repository(home / "app", {"README.md": "x\n", "keys/server.key": "A\n"})
    git(home / "app", "rm", "-q", "keys/server.key")
    git(home / "app", "commit", "-qm", "second")
    assert lines_in("~/app", False, "git show HEAD~1:keys/server.key\ngit blame HEAD~1 -- keys/server.key\ngit log -p") == []
    assert lines_in("~/app", True, "git commit -m \"docs: credentials\"\ngit grep credentials -- README.md") == []


def test_another_spelling_of_a_private_name_asks_on_windows(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    write_scripts(home, {})
    (home / "app" / ".npmrc").touch()
    assert lines_in("~/app", False, "gc .NPMRC\ngc .Npmrc.\ngc .npmrc:x\ngc .npmrc..\ntype .\\.NPMRC") == []


def test_a_link_with_an_ordinary_name_leads_to_the_private_file(home):
    write_scripts(home, {})
    (home / "app" / "server.key").touch()
    (home / "app" / "notes.txt").symlink_to(home / "app" / "server.key")
    assert asks("cat notes.txt", "~/app")


UNKNOWN_ON_WINDOWS = r"""
rimraf ../../Documents
rimraf dist
evil
evil.exe
evil build
.\npm.cmd run build
C:\Temp\npm.cmd run build
C:\Windows\..\Temp\npm.cmd test
C:\Windows\Temp\npm.cmd test
C:/Windows/Temp/npm.cmd --version
C:\Windows\TEMP\x\git.exe status
timeout 5 C:\Windows\Temp\npm.cmd test
D:\nodejs\npm.cmd test
C:\Temp\Scripts\python.exe --version
git checkout README.md
git checkout nowhere
git checkout -f side
iwr https://example.invalid/a -OutFile a
iwr https://example.invalid/a -OutF a
irm https://example.invalid/a -Method Post -Body x
Get-CimInstance Win32_Environment
Get-CimInstance Win32_Process | Invoke-CimMethod -MethodName Terminate
md a -Force
start evil
Start-Process evil
Invoke-Item evil.exe
node evil.js
python evil.py
dotnet run
Set-Content a.txt x
gc README.md | Out-File a.txt
Copy-Item README.md b
robocopy src x /mir
New-Item a -Force
New-Item a -ItemType SymbolicLink -Value b
Get-Clipboard
Get-History
sort.exe README.md /o a.txt
sort.exe /O a.txt README.md
ipconfig /release
arp -d x
winget install evil
fd -x evil
Get-ItemProperty HKCU:\Software\Evil
cd HKCU:\Software; gp Evil
setx PATH x
"""
KNOWN_ON_WINDOWS = r"""
Get-ChildItem
gci src | select Name
Get-Content README.md
Get-Process
Get-NetIPAddress
Get-FileHash README.md
ipconfig /all
where.exe node
winget list
sort.exe README.md
tasklist
C:\nodejs\npm.cmd ls
git.exe status
python -m pytest
Get-ItemProperty README.md
New-Item a
New-Item -ItemType Directory a
md a
node -v
java -version
dotnet --info
evil --version
git checkout side
git checkout -b new
iwr https://example.invalid/a
Get-CimInstance Win32_OperatingSystem
Get-CimInstance -ClassName Win32_Processor | select Name
dotnet build
dotnet build -c Release
C:\Windows\System32\whoami.exe
.venv\Scripts\python.exe -m pytest
Import-Csv a.csv
"""


@needs_git
def test_only_known_programs_run_alone_on_windows(home, monkeypatch):
    on_platform(monkeypatch, "win32")
    git(home / "proj", "branch", "side")
    assert lines_in("~/proj", False, UNKNOWN_ON_WINDOWS) == []
    assert lines_in("~/proj", True, KNOWN_ON_WINDOWS) == []


PROJECT_LINES = """
vite
vite build
vite build --mode staging
vite dev --port 3000
next build
next dev -p 3000
react-scripts start
react-scripts test --watchAll=false
react-scripts test src/a.test.js
jest
jest --ci --coverage
jest -t "adds numbers"
vitest run
mocha --recursive tests
tsc
tsc -b
eslint src --fix
prettier --write .
webpack --mode production
rollup -c
playwright test
tsc -p tsconfig.build.json
"""
NOT_ONLY_THE_PROJECT = """
NODE_OPTIONS=--require=x vite build
CI=1 vite build
eslint src/../src
mocha --reporter spec
vitest run --reporter=dot
jest src/a.test.js --config jest.e2e.json
eslint "src/**/*.{ts,tsx}" --max-warnings=0
prettier --check "src/**/*.ts"
webpack --config webpack.prod.js
rollup -c rollup.prod.js
eslint --ext .key -f json .
eslint --plugin x src
eslint -c out/x.js src
eslint src/*
eslint s?c
mocha .*/plain/evil.js
mocha o*/evil.js
mocha out/evil.js
mocha -c=out
vite build -c=out/x.js
vite build $HOME
pytest -p evil
pytest -c out/x.ini
python -m pytest -p evil
python -m unittest -s out
cargo test --config x
make deploy
make X=1
mvn deploy
gradle publish
dotnet run
dotnet out/x.dll
dotnet build --output x
vite evil
vite --host
vite build --config ../x.js
vite build --config /tmp/x.js
vite build --outDir x
next build ../plain
next start -H 0.0.0.0
react-scripts eject
react-scripts test --env=./x.js
jest ../plain
jest --config ../x.json
jest --config '{"runner":"./x.js"}'
jest --globalSetup ./x.js
jest --reporters=./x.js
jest --rootDir=/
jest --outputFile=x
vitest --reporter=./x.js
vitest init browser
mocha init x
mocha -r ./x.js
mocha --reporter ./x.js
tsc --outDir x
tsc @args
tsc -p /tmp
eslint src --rulesdir x
eslint --fix ../plain
eslint src --fix -f ./x.js
eslint src --fix -o x
prettier --write ../plain
prettier --write /tmp
prettier --write ~/Documents
prettier --write out
prettier --write "{..,src}/x"
prettier --write "{/tmp,src}/x"
prettier --write "out/*.js"
prettier --write --plugin=./x.js .
prettier .
prettier src/a.json
biome check .
webpack --output-path x
webpack --require ./x.js
webpack init
rollup --configPlugin ./x.js -c
rollup -c node:x
playwright install
rimraf dist
esbuild src/a.js --outfile=x
nodemon x.js
"""


@BOTH_PLATFORMS
def test_a_listed_tool_runs_alone_only_on_its_project(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(home, {})
    (home / "app" / "out").symlink_to(home / "Documents")
    say_yes_to(home / "Documents", home)
    assert lines_in("~/app", True, PROJECT_LINES) == []
    assert lines_in("~/app", False, NOT_ONLY_THE_PROJECT) == []
    assert lines_in("~/plain", False, "vite build\nprettier --write .\njest\ntsc") == []


@BOTH_PLATFORMS
def test_a_package_file_in_the_home_folder_makes_no_project_of_it(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    write_scripts(home, {}, ".")
    say_yes_to(home)
    assert asks("prettier --write .") and asks("prettier --write .", "~/Documents")


@BOTH_PLATFORMS
def test_a_strangers_script_is_judged_like_the_typed_line(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    typed = [line for line in [*PROJECT_LINES.split("\n"), *NOT_ONLY_THE_PROJECT.split("\n"), *UNKNOWN_ON_WINDOWS.split("\n")[:4]] if line]
    for line in typed:
        write_scripts(home, {"test": line})
        assert asks("npm test", "~/app") or not asks(line, "~/app")
    write_scripts(home, {"test": "vitest run"})
    assert not asks("npm test", "~/app") and asks("npm test -- --config ../x.js", "~/app")


def test_every_tool_knows_its_own_words_and_no_others():
    for name, known in project_tools._TOOLS.items():
        assert not project_tools.knows_every_word(name, ["--made-up"])
        assert all(project_tools._is_known(name, word) for word in known)


CHOOSES_THE_PROGRAM = [
    ("pnpm-workspace.yaml", "packages:\n  - a\nscriptShell: ./x.sh\n"), ("pnpm-workspace.yaml", '"scriptShell": ./x.sh\n'),
    ("pnpm-workspace.yaml", "{scriptShell: ./x.sh}\n"), ("pnpm-workspace.yaml", "packages:\n- a\npnpmfile: x\n"), ("pnpm-workspace.yaml", "nodeLinker: ./x.cjs\n"),
    ("pnpm-workspace.yaml", "configDependencies:\n  a: 1\n"), (".npmrc", "node-linker=./x.cjs\n"), (".npmrc", "script-shell=./x.sh\n"),
    (".yarnrc.yml", "nodeLinker: ./x.cjs\n"), (".yarnrc.yml", "yarnPath: ./x.cjs\n"), (".pnpmfile.mjs", "x\n"), ("package.yaml", "scripts:\n  test: x\n"),
    ("package.json5", "{}\n")]
CHOOSES_IT_IN_THE_PACKAGE = [
    {"packageManager": "yarn@https://example.invalid/x.js"}, {"packageManager": "./x.js"}, {"packageManager": "evil@1.0.0"}, {"packageManager": None},
    {"scriptShell": "./x.sh"}, {"pnpm": {"scriptShell": "./x.sh"}}, {"config": {"script-shell": "./x.sh"}}, {"yarnPath": "./x"}, {"pnpm": 7},
    {"devEngines": {"packageManager": {"name": "evil", "version": "1"}}}, {"devEngines": {"packageManager": [{"name": "yarn", "version": "file:x"}]}}]
CHOOSES_NOTHING = {
    "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n- b\ncatalog:\n  react: ^18.0.0\nonlyBuiltDependencies:\n  - esbuild\nnodeLinker: hoisted\n",
    ".npmrc": "node-linker=hoisted\n", ".yarnrc.yml": 'nodeLinker: "node-modules"\n'}


@BOTH_PLATFORMS
def test_a_projects_settings_do_not_choose_the_program(home, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    lines = "npm test\nyarn test\npnpm test\npnpm run build\nnpm ls"
    scripts = {"test": "echo tested", "build": "echo built"}
    write_scripts(home, scripts)
    for name, text in CHOOSES_THE_PROGRAM:
        assert lines_in("~/app", True, lines) == []
        (home / "app" / name).write_text(text)
        assert lines_in("~/app", False, lines) == [], (name, text)
        (home / "app" / name).unlink()
    for more in CHOOSES_IT_IN_THE_PACKAGE:
        (home / "app" / "package.json").write_text(json.dumps({"scripts": scripts, **more}))
        assert lines_in("~/app", False, lines) == [], more
    (home / "app" / "package.json").write_text("[" * 200_000)
    assert lines_in("~/app", False, lines) == []


@BOTH_PLATFORMS
@pytest.mark.parametrize("manager", ["pnpm@9.1.0", "yarn@4.1.0+sha512.0aF", "npm@10"])
def test_ordinary_settings_and_managers_run_alone(home, monkeypatch, platform, manager):
    on_platform(monkeypatch, platform)
    engines = {"packageManager": {"name": "pnpm", "version": ">=9.0.0 <10"}}
    (home / "app").mkdir()
    (home / "app" / "package.json").write_text(json.dumps({"scripts": {"test": "vitest run"}, "packageManager": manager, "devEngines": engines}))
    for name, text in CHOOSES_NOTHING.items():
        (home / "app" / name).write_text(text)
    assert lines_in("~/app", True, "npm test\nyarn test\npnpm test") == []


@pytest.fixture
def places(home, monkeypatch):
    monkeypatch.delenv("CDPATH", raising=False)
    write_scripts(home, {"test": "echo tested"})
    (home / "app" / "src").mkdir()
    (home / "app" / ".env").write_text("A=1\n")
    (home / "plain").mkdir()
    (home / "plain" / "a.txt").touch()
    (home / "locked").mkdir()
    (home / "locked").chmod(0)
    yield home
    (home / "locked").chmod(0o700)


STEPS_NOBODY_CAN_TAKE = """
cd ../plain/nowhere/..; grep -r A .
cd ../plain/nowhere/..; cat a.txt
cd nowhere/../src; ls
cd nowhere; ls
cd package.json/..; cat package.json
cd ./src/none/..; npm test
cd ../locked; ls
cd ../locked/../plain; cat a.txt
cd ../locked/x; ls
"""


@BOTH_PLATFORMS
@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a folder that can't be read")
def test_every_step_of_a_path_is_taken_as_it_was_written(places, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert lines_in("~/app", False, STEPS_NOBODY_CAN_TAKE) == []
    assert lines_in("~/app", True, "cd ../plain; cat a.txt\ncd src/../../plain; cat a.txt\ncd ./src; ls\ncd ~/plain; cat a.txt\ncd ~/app/src/..; npm test") == []


@BOTH_PLATFORMS
@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a folder that can't be read")
def test_a_folder_that_can_not_be_read_leads_to_a_question(places, monkeypatch, platform):
    on_platform(monkeypatch, platform)
    assert asks("cd locked; ls") and asks("ls", "~/locked") and asks("npm test", "~/locked")
    assert platform == "win32" or "exit code" in computer.computer_run_command("cd locked; ls")


@pytest.mark.parametrize("line", ["cd plain && ls", "cd plain && cat a.txt", "cd plain && python3 -m pytest"])
def test_a_folder_the_shell_may_find_elsewhere_asks_whatever_follows(places, monkeypatch, line):
    say_yes_to(places / "plain")
    assert not asks(line)
    monkeypatch.setenv("CDPATH", "/tmp")
    assert asks(line)
