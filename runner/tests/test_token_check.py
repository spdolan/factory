"""Tests for `scripts/factory token-check`. gh is a stub on PATH, so nothing reaches GitHub.

The stub logs every call's arguments to calls.log, and each `gh api` call to api.log as
"login|token PATH", by whether a token was in its environment. Calls made with the fake token
(GH_TOKEN) are answered from files: `reach` lists the repositories the token covers, `public`
the public ones (readable by any token), `badtoken` makes every token call a 401. Calls with
the user's own login read config.yml from configs/. The token value is fake.

Run: python3 -m unittest discover -s runner/tests
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

FACTORY = Path(__file__).resolve().parents[2] / "scripts" / "factory"
TOKEN = "fake-factory-token"

STUB = r'''#!/usr/bin/env bash
echo "$*" >> "$STUB_DIR/calls.log"
listed() { grep -qxF -- "$1" "$STUB_DIR/$2" 2>/dev/null; }
case "$1 $2" in
  "auth status") exit 0 ;;
  "api user") echo me ;;
  "repo list") echo "$3" >> "$STUB_DIR/owners.log"; cat "$STUB_DIR/repos" ;;
  "api repos/"*)
    path="${2#repos/}"
    if [ -z "${GH_TOKEN:-}" ]; then
      echo "login $path" >> "$STUB_DIR/api.log"
      case "$path" in
        */contents/.github/factory/config.yml)
          repo="${path%%/contents/*}"
          cat "$STUB_DIR/configs/${repo//\//__}" 2>/dev/null || { echo "gh: Not Found (HTTP 404)" >&2; exit 1; } ;;
        *) echo "unexpected login call: $*" >&2; exit 1 ;;
      esac
      exit 0
    fi
    [ "$GH_TOKEN" = "$EXPECT_TOKEN" ] || { echo "wrong token" >&2; exit 1; }
    echo "token $path" >> "$STUB_DIR/api.log"
    [ ! -e "$STUB_DIR/badtoken" ] || { echo "gh: Bad credentials (HTTP 401)" >&2; exit 1; }
    if listed "${path%%\?*}" errors; then echo "gh: Server Error (HTTP 502)" >&2; exit 1; fi
    case "$path" in
      */*/collaborators*)
        repo="${path%%/collaborators*}"
        if listed "$repo" reach; then exit 0; fi
        echo "gh: Resource not accessible by personal access token (HTTP 403)" >&2; exit 1 ;;
      */*)
        if listed "$path" public; then echo false
        elif listed "$path" reach; then echo true
        else echo "gh: Not Found (HTTP 404)" >&2; exit 1; fi ;;
    esac ;;
  *) echo "unexpected gh call: $*" >&2; exit 1 ;;
esac
'''


class TokenCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "bin").mkdir()
        (self.dir / "configs").mkdir()
        gh = self.dir / "bin" / "gh"
        gh.write_text(STUB)
        gh.chmod(0o755)
        self.write("repos", "me/app\nme/site\nme/factory\n")
        self.write("reach", "me/app\nme/site\nme/archive\n")
        self.write("public", "me/site\nme/factory\n")
        self.config("me/app", "sessions:\n  archive: me/archive\n")
        self.config("me/site", "sessions:\n  archive: me/archive\n")

    def write(self, name, text):
        (self.dir / name).write_text(text)

    def config(self, repo, text):
        (self.dir / "configs" / repo.replace("/", "__")).write_text(text)

    def run_cli(self, *args, token=TOKEN, command="token-check"):
        env = {"PATH": f"{self.dir / 'bin'}:{os.environ['PATH']}", "HOME": str(self.dir),
               "STUB_DIR": str(self.dir), "FACTORY_REPO": "me/factory", "EXPECT_TOKEN": TOKEN}
        if token is not None:
            env["FACTORY_GITHUB_TOKEN"] = token
        return subprocess.run([str(FACTORY), command, *args], env=env, text=True,
                              capture_output=True, check=False)

    def log(self, name):
        path = self.dir / name
        return path.read_text().splitlines() if path.exists() else []

    def test_all_reachable(self):
        out = self.run_cli()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("ok       me/app\n", out.stdout)
        self.assertIn("ok       me/site\n", out.stdout)
        self.assertIn("ok       me/archive (session archive)\n", out.stdout)
        self.assertIn("ok       can't reach the factory me/factory", out.stdout)
        self.assertIn("access only, not each permission's level", out.stdout)
        self.assertIn("All good.", out.stdout)

    def test_archive_is_checked_once_and_the_factory_never_as_a_consumer(self):
        self.run_cli()
        token_calls = [c for c in self.log("api.log") if c.startswith("token ")]
        self.assertEqual(token_calls.count("token me/archive"), 1)
        self.assertNotIn("login me/factory/contents/.github/factory/config.yml", self.log("api.log"))

    def test_config_is_read_with_the_users_login_and_access_with_the_token(self):
        self.run_cli()
        api = self.log("api.log")
        self.assertIn("login me/app/contents/.github/factory/config.yml", api)
        self.assertIn("token me/app", api)
        self.assertFalse([c for c in api if c.startswith("token ") and "contents" in c])

    def test_missing_private_repository(self):
        self.write("reach", "me/site\nme/archive\n")
        out = self.run_cli()
        self.assertEqual(out.returncode, 1)
        self.assertIn("MISSING  me/app: not in the token's repository access", out.stdout)
        self.assertIn("Repository access at https://github.com/settings/personal-access-tokens", out.stdout)
        self.assertIn("1 problem(s).", out.stdout)

    def test_missing_public_repository_is_found_by_the_collaborators_probe(self):
        self.write("reach", "me/app\nme/archive\n")
        out = self.run_cli()
        self.assertEqual(out.returncode, 1)
        self.assertIn("MISSING  me/site", out.stdout)
        self.assertIn("token me/site/collaborators?per_page=1", self.log("api.log"))

    def test_missing_archive(self):
        self.write("reach", "me/app\nme/site\n")
        out = self.run_cli()
        self.assertEqual(out.returncode, 1)
        self.assertIn("MISSING  me/archive (session archive): not in the token's repository access", out.stdout)

    def test_repository_without_config_has_no_archive(self):
        (self.dir / "configs" / "me__app").unlink()
        (self.dir / "configs" / "me__site").unlink()
        out = self.run_cli()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("me/archive", out.stdout)

    def test_token_that_reaches_the_factory_is_a_problem(self):
        self.write("reach", "me/app\nme/site\nme/archive\nme/factory\n")
        out = self.run_cli()
        self.assertEqual(out.returncode, 1)
        self.assertIn("PROBLEM  the token reaches the factory me/factory", out.stdout)

    def test_rejected_token(self):
        self.write("badtoken", "")
        out = self.run_cli()
        self.assertEqual(out.returncode, 1)
        self.assertIn("HTTP 401", out.stdout)
        self.assertEqual(len([c for c in self.log("api.log") if c.startswith("token ")]), 1)

    def test_other_errors_are_problems_not_missing(self):
        self.write("errors", "me/app\n")
        out = self.run_cli()
        self.assertEqual(out.returncode, 1)
        self.assertIn("error    me/app: can't check (gh: Server Error (HTTP 502))", out.stdout)
        self.assertNotIn("MISSING", out.stdout)

    def test_owner(self):
        out = self.run_cli("--owner", "acme")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(self.log("owners.log"), ["acme"])
        self.assertNotIn("api user", self.log("calls.log"))

    def test_needs_the_token_in_the_environment(self):
        out = self.run_cli(token=None)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("export FACTORY_GITHUB_TOKEN", out.stderr)
        self.assertEqual(self.log("calls.log"), [])

    def test_refuses_the_token_as_an_argument(self):
        out = self.run_cli("--token", "x")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("unknown option --token", out.stderr)

    def test_token_never_on_a_command_line_or_in_output(self):
        self.write("reach", "me/site\n")
        out = self.run_cli()
        self.assertNotIn(TOKEN, "\n".join(self.log("calls.log")))
        self.assertNotIn(TOKEN, out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
