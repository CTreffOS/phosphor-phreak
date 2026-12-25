"""CI trust boundaries and the release metadata used by deployments."""

import os
import subprocess
import sys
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
        build = next(s for s in image["steps"] if "docker/build-push-action@" in s.get("uses", ""))
        self.assertEqual(build["with"]["push"], "false")
        self.assertEqual(build["with"]["github-token"], "")
        self.assertEqual(build["with"]["load"], "true")
        self.assertIn("tests/check_manager_image.py", image["steps"][-1]["run"])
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

    def test_image_smoke_check_loads_without_host_manager(self):
        # Only the container has the native preview engine in this job.
        subprocess.run(
            [sys.executable, "-c", "import sys; sys.modules['manager'] = None; import check_manager_image"],
            cwd=ROOT / "tests", check=True,
        )

    def test_manager_images_need_no_firmware_build_or_sdk_cleanup(self):
        dockerfile = (ROOT / "manager/Dockerfile").read_text()
        for forbidden in ("espressif/idf", "idf.py", "web_bundle", "FIRMWARE_VERSION", "--from=firmware"):
            self.assertNotIn(forbidden, dockerfile)
        for asset in ("manager/fonts", "manager/static/ui/", "manager/static/usb/esptool.js"):
            self.assertIn(asset, dockerfile)
        self.assertIn("pnpm test && pnpm run build", dockerfile)
        for name in ("manager-image-check", "manager-image"):
            with self.subTest(job=name):
                steps = self.ci["jobs"][name]["steps"]
                self.assertNotIn("sudo rm", str(steps))
                self.assertNotIn("FIRMWARE_VERSION", str(steps))

    def test_firmware_check_runs_on_every_pr_and_only_compiles_relevant_diffs(self):
        self.assertFalse(self.ci["on"]["pull_request"])
        job = self.ci["jobs"]["firmware-check"]
        self.assertEqual(job["if"], "github.event_name == 'pull_request'")
        self.assertNotIn("needs", job)
        for forbidden in ("secrets.", "environment", "upload-artifact", "release.py", "permissions"):
            self.assertNotIn(forbidden, str(job))
        checkout, select, compile_step = job["steps"]
        self.assertEqual(checkout["with"]["fetch-depth"], "2")
        self.assertEqual(compile_step["if"], f"steps.{select['id']}.outputs.compile == 'true'")
        self.assertIn(self.firmware["jobs"]["firmware-build"]["container"], compile_step["run"])
        self.assertIn("bash firmware/ci-build.sh", compile_step["run"])
        with tempfile.TemporaryDirectory() as folder:
            def git(*args):
                subprocess.run(["git", "-c", "user.name=CI", "-c", "user.email=ci@example.invalid",
                                *args], cwd=folder, check=True)

            git("init", "-q")
            git("commit", "-qm", "base", "--allow-empty")
            output = Path(folder) / "output"

            def select_inputs():
                output.write_text("")
                return subprocess.run(["bash", "-e", "-c", select["run"]], cwd=folder,
                                      env=os.environ | {"GITHUB_OUTPUT": str(output)}, capture_output=True)

            self.assertNotEqual(select_inputs().returncode, 0)  # Missing base must fail the check.
            for path in ("firmware/main/node.c", "firmware/main/certs/manager_roots.pem",
                         "firmware/engine.rs", "firmware/CMakeLists.txt", "firmware/sdkconfig.signed",
                         "firmware/sdkconfig.defaults", "firmware/partitions.csv", "firmware/ci-build.sh",
                         "manager/stand_name.py", ".github/workflows/ci.yml", ".github/workflows/firmware.yml",
                         "rust-toolchain.toml", "justfile",
                         "manager/Dockerfile", "manager/app.py", "manager/frontend/src/manager.css", "README.md"):
                with self.subTest(path=path):
                    target = Path(folder) / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.touch()
                    git("add", path)
                    git("commit", "-qm", path)
                    select_inputs().check_returncode()
                    expected = path.startswith(("firmware/", ".github/")) or path in (
                        "manager/stand_name.py", "rust-toolchain.toml", "justfile")
                    self.assertEqual(output.read_text().strip(), f"compile={str(expected).lower()}")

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
            {
                "WATCHTOWER_TOKEN": "${{ secrets.WATCHTOWER_TOKEN }}",
                "WATCHTOWER_UPDATE_URI": "${{ vars.WATCHTOWER_UPDATE_URI }}",
            },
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
        self.assertIn('"${WATCHTOWER_UPDATE_URI}"', script)
        self.assertNotIn("https://", script)
        uri = (f"http://127.0.0.1:{server.server_port}"
               "/v1/update?image=ghcr.io/ctreffos/phosphor-phreak")
        for token, uri_set, status, success in [
            ("test-token", True, 200, True),
            ("test-token", True, 503, False),
            ("", True, 200, False),
            ("test-token", False, 200, False),
        ]:
            sent = bool(token) and uri_set
            with self.subTest(token_set=bool(token), uri_set=uri_set, status=status):
                requests.clear()
                Watchtower.status = status
                result = subprocess.run(
                    ["bash", "-e", "-c", script], capture_output=True, text=True,
                    env=os.environ | {
                        "WATCHTOWER_TOKEN": token,
                        "WATCHTOWER_UPDATE_URI": uri if uri_set else "",
                        "NO_PROXY": "127.0.0.1",
                        "no_proxy": "127.0.0.1",
                    },
                    timeout=5,
                )
                self.assertEqual(result.returncode == 0, success, result.stderr)
                self.assertEqual(
                    requests,
                    [("/v1/update?image=ghcr.io/ctreffos/phosphor-phreak",
                      f"Bearer {token}")] if sent else [],
                )
                if sent:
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

    def test_signing_consumes_only_this_runs_build_and_exports_only_the_bundle(self):
        jobs = self.firmware["jobs"]
        self.assertEqual(self.firmware["permissions"], {"contents": "read"})
        build, sign = jobs["firmware-build"], jobs["firmware-sign"]
        self.assertNotIn("secrets.", str(build))
        self.assertEqual(sign["needs"], "firmware-build")
        self.assertEqual(sign["environment"], "firmware-signing")
        self.assertFalse(any("checkout@" in s.get("uses", "") for s in sign["steps"]))
        download = next(s for s in sign["steps"] if "download-artifact@" in s.get("uses", ""))
        self.assertEqual(
            download["with"],
            {"name": "${{ needs.firmware-build.outputs.build_artifact }}", "path": "${{ runner.temp }}/unsigned"},
        )
        self.assertEqual(build["outputs"]["build_artifact"], build["steps"][-1]["with"]["name"])
        self.assertEqual(build["outputs"]["source_commit"], "${{ steps.ancestry.outputs.source_commit }}")
        signing = step(sign, "Sign application and assemble verified complete bundle")
        self.assertEqual(
            signing["env"]["FIRMWARE_SIGNING_KEY_B64"],
            "${{ secrets.FIRMWARE_SIGNING_KEY_B64 }}",
        )
        self.assertIn("-m firmware.bundle", signing["run"])
        self.assertIn("verify_signature", signing["run"])
        self.assertIn("trap 'rm -f", signing["run"])
        upload = sign["steps"][-1]["with"]
        self.assertEqual(upload["retention-days"], "30")
        self.assertEqual(upload["path"], "${{ runner.temp }}/firmware-*.zip")

    def test_shared_renderer_uses_the_same_rust_compiler(self):
        dockerfile = (ROOT / "manager/Dockerfile").read_text()
        build = self.firmware["jobs"]["firmware-build"]
        command = step(build, "Build unsigned application and installation files")["run"]
        self.assertIn('bash firmware/ci-build.sh "$FIRMWARE_BUILD" "${GITHUB_REF_NAME#v}"', command)
        script = (ROOT / "firmware/ci-build.sh").read_text()
        rust = tomllib.loads((ROOT / "rust-toolchain.toml").read_text())["toolchain"]["channel"]
        self.assertIn(f"FROM rust:{rust}-slim AS engine", dockerfile)
        self.assertIn(f"RUST_TOOLCHAIN={rust}\n", script)
        self.assertIn("-DIDF_TARGET=esp32c3", script)
        self.assertIn("sdkconfig.defaults;sdkconfig.signed", script)

    def test_image_metadata_preserves_deployment_tags_and_lowercases_the_owner(self):
        script = step(self.ci["jobs"]["manager-image"], "Image tags")["run"]
        cases = [
            ("branch", "main", "latest"),
            ("tag", "v0.4.0", "git-v0-4-0"),
            ("tag", "Preview/USB_Fix", "git-preview-usb-fix"),
            ("tag", "v0.4.0-rc1", "git-v0-4-0-rc1"),
            ("tag", "X" * 100, "git-" + "x" * 63),
        ]
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "output"
            for ref_type, ref, tag in cases:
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
                            "tags<<EOF",
                            "ghcr.io/ctreffos/phosphor-phreak:" + "a" * 40,
                            f"ghcr.io/ctreffos/phosphor-phreak:{tag}", "EOF",
                        ],
                    )

    def test_release_guard_rejects_unmerged_commits_before_running_project_code(self):
        script = step(self.firmware["jobs"]["firmware-build"], "Check default-branch ancestry")["run"]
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
            for sha, allowed in [(reviewed, True), (unmerged, False)]:
                with self.subTest(sha=sha):
                    git("checkout", "-q", "--detach", sha)
                    output = Path(folder) / "output"
                    output.write_text("")
                    result = subprocess.run(
                        ["bash", "-c", script], cwd=folder, capture_output=True,
                        env=os.environ | {
                            "GITHUB_WORKSPACE": folder, "GITHUB_SHA": sha,
                            "GITHUB_OUTPUT": str(output), "DEFAULT_BRANCH": "main",
                        },
                    )
                    self.assertEqual(result.returncode == 0, allowed, result.stderr)
                    self.assertEqual(output.read_text(), f"source_commit={sha}\n" if allowed else "")


if __name__ == "__main__":
    unittest.main()
