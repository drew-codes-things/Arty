import os
import stat
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "provision.sh"
FAKE_SSH = """#!/bin/bash
target=$1
shift
case "$target $*" in
  "proxmox pct exec 104 -- bash -s") sed "s#/srv/ai#$SERVER#g" | bash -s ;;
  "ai@192.0.2.14 "*authorized_keys*) [ -z "${PC_REFUSES:-}" ] || exit 1; HOME=$PC bash -c "$*" ;;
  *) cat > /dev/null ;;
esac
"""
FAKE_KEYGEN = """#!/bin/bash
while [ $# -gt 0 ]; do
  if [ "$1" = -f ]; then file=$2; fi
  shift
done
echo "made up private key" > "$file"
echo "ssh-ed25519 MADEUP$RANDOM arty-workspace" > "$file.pub"
"""
ADDRESSES = {"AI_ADDRESS": "192.0.2.13", "DESKTOP_ADDRESS": "192.0.2.14", "HOST_ADDRESS": "192.0.2.253",
             "NETWORK": "192.0.2.0/24"}


class WorkspaceKey(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="arty-workspace-key-")))
        self.key = self.root / "server/mcp/workspace_key"
        self.key.parent.mkdir(parents=True)
        self.allowed = self.root / "pc/.ssh/authorized_keys"
        tools = self.root / "tools"
        tools.mkdir()
        for name, body in (("ssh", FAKE_SSH), ("scp", "#!/bin/sh\n"), ("ssh-keygen", FAKE_KEYGEN)):
            (tools / name).write_text(body)
            (tools / name).chmod(0o755)
        self.env = {**os.environ, **ADDRESSES, "PATH": f"{tools}:{os.environ['PATH']}", "ARTY_HOSTS_FILE": "/dev/null",
                    "PROXMOX": "proxmox", "CT": "104", "DESKTOP": "ai@192.0.2.14", "SERVER": str(self.root / "server"),
                    "PC": str(self.root / "pc")}
        (self.root / "pc").mkdir()

    def provision(self, **settings) -> subprocess.CompletedProcess:
        return subprocess.run([str(SCRIPT)], env={**self.env, **settings}, capture_output=True, text=True, timeout=60)

    def test_a_new_server_gets_a_key_only_its_owner_can_read_and_the_pc_accepts_it(self):
        result = self.provision()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(stat.S_IMODE(self.key.stat().st_mode), 0o600)
        self.assertEqual(self.allowed.read_text(), self.key.with_name("workspace_key.pub").read_text())
        self.assertEqual(stat.S_IMODE(self.allowed.stat().st_mode), 0o600)
        self.assertNotIn("private", result.stdout + result.stderr)

    def test_a_key_that_is_there_is_left_alone_and_never_allowed_again(self):
        self.key.write_text("the old key")
        result = self.provision()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.key.read_text(), "the old key")
        self.assertFalse(self.allowed.exists())

    def test_an_empty_or_unreadable_key_is_told_and_left_alone(self):
        for name, spoil in (("empty", self.key.touch), ("a link to nothing", lambda: self.key.symlink_to("nowhere")), ("a folder", self.key.mkdir)):
            with self.subTest(key=name):
                spoil()
                result = self.provision()
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("already there", result.stdout)
                self.assertIn("workspace_key is empty or can't be read", result.stderr)
                self.assertFalse(self.allowed.exists())
                self.assertEqual([path.name for path in self.key.parent.iterdir()], ["workspace_key"])
                self.key.rmdir() if self.key.is_dir() else self.key.unlink()

    def test_the_other_keys_the_pc_accepts_stay(self):
        self.allowed.parent.mkdir()
        self.allowed.write_text("ssh-ed25519 LAPTOP me")
        self.assertEqual(self.provision().returncode, 0)
        lines = self.allowed.read_text().splitlines()
        self.assertEqual((len(lines), lines[0]), (2, "ssh-ed25519 LAPTOP me"))

    def test_a_run_the_pc_cut_short_is_finished_by_the_next(self):
        self.assertNotEqual(self.provision(PC_REFUSES="1").returncode, 0)
        self.assertFalse(self.key.exists())
        self.assertEqual(self.provision().returncode, 0)
        self.assertEqual(self.allowed.read_text(), self.key.with_name("workspace_key.pub").read_text())
        self.assertEqual(sorted(path.name for path in self.key.parent.iterdir()), ["workspace_key", "workspace_key.pub"])


if __name__ == "__main__":
    unittest.main()
