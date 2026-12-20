"""CI trust boundaries and the release metadata used by deployments."""

import os
import subprocess
import tempfile
import threading
import tomllib
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def workflow(name):
    # Actions uses YAML 1.2: unlike SafeLoader's YAML 1.1, "on" is not a bool.
    return yaml.load(
        (ROOT / ".github/workflows" / name).read_text(), Loader=yaml.BaseLoader
    )


def step(job, name):
    return next(s for s in job["steps"] if s.get("name") == name)


class CI(unittest.TestCase):
    def setUp(self):
        self.ci = workflow("ci.yml")
        self.firmware = workflow("firmware.yml")

    def test_prs_run_tests_and_build_without_publishing_or_signing(self):
        self.assertIn("pull_request", self.ci["on"])
        self.assertNotIn("pull_request_target", self.ci["on"])
        self.assertEqual(self.ci["permissions"], {"contents": "read"})
        tests = self.ci["jobs"]["tests"]
        commands = step(tests, "Build preview engine and run tests")["run"]
        self.assertIn("sh firmware/build-engine.sh", commands)
        self.assertIn("uv run --locked python -m unittest discover -s tests", commands)
        image = self.ci["jobs"]["manager-image-check"]
        self.assertEqual(image["needs"], "tests")
        self.assertEqual(image["if"], "github.event_name == 'pull_request'")
        self.assertNotIn("permissions", image)
        self.assertNotIn("secrets.", str(image))
        build = image["steps"][-1]
        self.assertEqual(build["with"]["push"], "false")
        self.assertEqual(build["with"]["github-token"], "")
        self.assertEqual(self.firmware["on"], {"push": {"tags": ["v*"]}})

    def test_design_checks_run_before_image_builds(self):
        check = step(self.ci["jobs"]["tests"], "Check DESIGN.md and Manager styles")
        self.assertEqual(check["working-directory"], "manager/frontend")
        self.assertIn("pnpm install --frozen-lockfile --ignore-scripts", check["run"])
        self.assertIn("pnpm --silent run lint:design", check["run"])
        self.assertIn("pnpm run lint", check["run"].splitlines())
        self.assertIn("pnpm test", check["run"].splitlines())
        self.assertNotIn("continue-on-error", check)

    def test_only_tested_pushes_publish_images(self):
        self.assertEqual(self.ci["on"]["push"], {"branches": ["main"], "tags": ["**"]})
        image = self.ci["jobs"]["manager-image"]
        self.assertEqual(image["needs"], "tests")
        self.assertIn("github.event_name == 'push'", image["if"])
        self.assertIn("github.event.repository.default_branch", image["if"])
        self.assertIn("github.ref_type == 'tag'", image["if"])
        self.assertEqual(image["permissions"]["packages"], "write")
        login = next(s for s in image["steps"] if "docker/login-action@" in s.get("uses", ""))
        self.assertEqual(login["with"]["registry"], "ghcr.io")
        self.assertEqual(login["with"]["password"], "${{ secrets.GITHUB_TOKEN }}")

    def test_both_image_jobs_reclaim_disk_before_starting_buildkit(self):
        for name in ("manager-image-check", "manager-image"):
            with self.subTest(job=name):
                steps = self.ci["jobs"][name]["steps"]
                cleanup = step(self.ci["jobs"][name], "Free disk space for ESP-IDF")
                builder = next(
                    s for s in steps
                    if s.get("uses", "").startswith("docker/setup-buildx-action@")
                )
                self.assertLess(steps.index(cleanup), steps.index(builder))
                self.assertEqual(
                    cleanup["run"].splitlines(),
                    [
                        "df -h /",
                        "sudo rm -rf -- /usr/share/dotnet /usr/local/lib/android /usr/share/swift",
                        "df -h /",
                    ],
                )

    def test_watchtower_only_runs_after_upstream_main_image_publication(self):
        job = self.ci["jobs"]["watchtower-update"]
        self.assertEqual(job["needs"], "manager-image")
        self.assertEqual(
            " ".join(job["if"].split()),
            "github.repository == 'CTreffOS/phosphor-phreak' && "
            "github.event_name == 'push' && github.ref == 'refs/heads/main'",
        )
        self.assertEqual(job["permissions"], {})
        self.assertEqual(len(job["steps"]), 1)
        self.assertEqual(
            job["steps"][0]["env"],
            {"WATCHTOWER_TOKEN": "${{ secrets.WATCHTOWER_TOKEN }}"},
        )

    def test_watchtower_request_authenticates_and_reports_failures(self):
        requests = []

        class Watchtower(BaseHTTPRequestHandler):
            status = 200

            def do_POST(self):
                requests.append((self.path, self.headers.get("Authorization")))
                self.send_response(self.status)
                self.end_headers()
                self.wfile.write(b"watchtower response")

            def log_message(self, *_):
                pass

        server = HTTPServer(("127.0.0.1", 0), Watchtower)
        self.addCleanup(server.server_close)
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        script = self.ci["jobs"]["watchtower-update"]["steps"][0]["run"]
        host = "https://watchtower-wasp.sxda.io"
        self.assertIn(host, script)
        script = script.replace(host, f"http://127.0.0.1:{server.server_port}")
        for token, status, success in [
            ("test-token", 200, True),
            ("test-token", 503, False),
            ("", 200, False),
        ]:
            with self.subTest(token_set=bool(token), status=status):
                requests.clear()
                Watchtower.status = status
                result = subprocess.run(
                    ["bash", "-e", "-c", script], capture_output=True, text=True,
                    env=os.environ | {
                        "WATCHTOWER_TOKEN": token,
                        "NO_PROXY": "127.0.0.1",
                        "no_proxy": "127.0.0.1",
                    },
                    timeout=5,
                )
                self.assertEqual(result.returncode == 0, success, result.stderr)
                self.assertEqual(
                    requests,
                    [("/v1/update?image=ghcr.io/ctreffos/phosphor-phreak",
                      f"Bearer {token}")] if token else [],
                )
                if token:
                    self.assertIn("watchtower response", result.stdout)
                    self.assertNotIn(token, result.stdout + result.stderr)

    def test_actions_are_pinned_and_jobs_use_ephemeral_hosted_runners(self):
        for flow in (self.ci, self.firmware):
            for job in flow["jobs"].values():
                self.assertEqual(job["runs-on"], "ubuntu-24.04")
                for item in job["steps"]:
                    if "uses" in item:
                        self.assertRegex(item["uses"], r"^[\w/-]+@[0-9a-f]{40}$")
                    if item.get("uses", "").startswith("actions/checkout@"):
                        self.assertEqual(item["with"]["persist-credentials"], "false")

    def test_signing_is_gated_and_consumes_only_this_runs_build(self):
        jobs = self.firmware["jobs"]
        self.assertEqual(self.firmware["permissions"], {"contents": "read"})
        for job in jobs.values():
            self.assertEqual(job["if"], "github.ref_protected")
        build, sign = jobs["firmware-build"], jobs["firmware-sign"]
        self.assertNotIn("secrets.", str(build))
        self.assertEqual(sign["needs"], "firmware-build")
        self.assertEqual(sign["environment"], "firmware-signing")
        self.assertFalse(any("checkout@" in s.get("uses", "") for s in sign["steps"]))
        download = sign["steps"][0]
        self.assertTrue(download["uses"].startswith("actions/download-artifact@"))
        self.assertEqual(
            download["with"],
            {"name": "firmware-build", "path": "${{ env.FIRMWARE_BUILD }}"},
        )
        signing = step(sign, "Sign and verify application")
        self.assertEqual(
            signing["env"]["FIRMWARE_SIGNING_KEY_B64"],
            "${{ secrets.FIRMWARE_SIGNING_KEY_B64 }}",
        )
        self.assertIn("1966080", signing["run"])
        self.assertIn("verify_signature", signing["run"])
        self.assertIn("trap 'rm -f", signing["run"])
        upload = sign["steps"][-1]["with"]
        self.assertEqual(upload["retention-days"], "30")
        self.assertEqual(
            upload["path"].splitlines(),
            ["${{ env.FIRMWARE_BUILD }}/signed.bin", "${{ env.FIRMWARE_BUILD }}/SHA256SUMS"],
        )

    def test_firmware_toolchains_match_the_manager_image(self):
        dockerfile = (ROOT / "manager/Dockerfile").read_text()
        build = self.firmware["jobs"]["firmware-build"]
        self.assertIn(f'FROM {build["container"]} AS firmware', dockerfile)
        rust = step(build, "Build unsigned application")["env"]["RUST_TOOLCHAIN"]
        toolchain = tomllib.loads((ROOT / "rust-toolchain.toml").read_text())["toolchain"]
        self.assertEqual(toolchain["channel"], rust)
        self.assertIn(f"FROM rust:{rust}-slim AS engine", dockerfile)
        self.assertEqual(
            self.firmware["jobs"]["firmware-sign"]["container"], build["container"]
        )

    def test_image_metadata_preserves_deployment_tags_and_lowercases_the_owner(self):
        script = step(self.ci["jobs"]["manager-image"], "Image tags and firmware version")["run"]
        cases = [
            ("branch", "main", "latest", ""),
            ("tag", "v0.4.0", "git-v0-4-0", "0.4.0"),
            ("tag", "Preview/USB_Fix", "git-preview-usb-fix", ""),
            ("tag", "v0.4.0-rc1", "git-v0-4-0-rc1", ""),
            ("tag", "X" * 100, "git-" + "x" * 63, ""),
        ]
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "output"
            for ref_type, ref, tag, version in cases:
                with self.subTest(ref=ref):
                    output.write_text("")
                    subprocess.run(
                        ["bash", "-e", "-c", script],
                        check=True,
                        env=os.environ | {
                            "GITHUB_REPOSITORY": "CTreffOS/phosphor-phreak",
                            "GITHUB_REF_TYPE": ref_type,
                            "GITHUB_REF_NAME": ref,
                            "GITHUB_SHA": "a" * 40,
                            "GITHUB_OUTPUT": str(output),
                        },
                    )
                    self.assertEqual(
                        output.read_text().splitlines(),
                        [
                            f"version={version}", "tags<<EOF",
                            "ghcr.io/ctreffos/phosphor-phreak:" + "a" * 40,
                            f"ghcr.io/ctreffos/phosphor-phreak:{tag}", "EOF",
                        ],
                    )

    def test_release_guard_rejects_non_releases_and_unmerged_commits(self):
        script = step(self.firmware["jobs"]["firmware-build"], "Check release tag")["run"]
        with tempfile.TemporaryDirectory() as folder:
            def git(*args):
                return subprocess.check_output(["git", "-C", folder, *args], text=True).strip()

            git("init", "-q", "--initial-branch=main")
            git("-c", "user.name=CI", "-c", "user.email=ci@example.invalid",
                "commit", "-qm", "Reviewed", "--allow-empty")
            reviewed = git("rev-parse", "HEAD")
            git("update-ref", "refs/remotes/origin/main", reviewed)
            git("-c", "user.name=CI", "-c", "user.email=ci@example.invalid",
                "commit", "-qm", "Not merged", "--allow-empty")
            unmerged = git("rev-parse", "HEAD")
            for tag, sha, allowed in [
                ("v0.4.0", reviewed, True),
                ("v0.4.0", unmerged, False),
                ("preview", reviewed, False),
                ("v0.4.0-rc1", reviewed, False),
                ("v" + "1" * 32 + ".0.0", reviewed, False),
            ]:
                with self.subTest(tag=tag, sha=sha):
                    result = subprocess.run(
                        ["bash", "-c", script], cwd=folder, capture_output=True,
                        env=os.environ | {
                            "GITHUB_WORKSPACE": folder, "GITHUB_SHA": sha,
                            "GITHUB_REF_NAME": tag, "DEFAULT_BRANCH": "main",
                        },
                    )
                    self.assertEqual(result.returncode == 0, allowed, result.stderr)


if __name__ == "__main__":
    unittest.main()
