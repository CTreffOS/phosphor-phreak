"""Protected-tag publication CLI. Never builds, signs, or replaces an asset."""

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

REPOSITORY = "CTreffOS/phosphor-phreak"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def request(url, token, method="GET", data=None, content_type="application/json",
            accept="application/vnd.github+json", *, statuses=None):
    headers = {
        "Accept": accept,
        "X-GitHub-Api-Version": "2022-11-28", "Content-Type": content_type,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.build_opener(NoRedirect).open(req, timeout=60) as response:
        if statuses and response.status not in statuses:
            raise ValueError(f"Unexpected HTTP status {response.status}.")
        data = response.read(4 * 1024 * 1024 + 1)
        if len(data) > 4 * 1024 * 1024:
            raise ValueError("Oversized HTTP response.")
        return data


def api_url(path):
    return os.environ.get("GITHUB_API_URL", "https://api.github.com") + "/repos/" + REPOSITORY + path


def api(path, method="GET", data=None):
    try:
        return json.loads(request(
            api_url(path), os.environ["GITHUB_TOKEN"], method,
            None if data is None else json.dumps(data).encode()))
    except urllib.error.HTTPError as error:
        if error.code == 404 and method == "GET":
            return None
        raise


def release_for(tag):
    release = api("/releases/tags/" + tag)
    if release is not None:
        return release
    # The tag endpoint only promises published releases; recover interrupted drafts too.
    page = 1
    while releases := api(f"/releases?per_page=100&page={page}"):
        for release in releases:
            if release["tag_name"] == tag:
                return release
        page += 1


def release_asset(release, tag):
    assets = release["assets"]
    if (len(assets) != 1 or assets[0]["name"] != f"firmware-{tag[1:]}.zip"
            or assets[0]["state"] != "uploaded"):
        raise ValueError("Release must contain exactly one complete firmware bundle; never replace it.")
    return assets[0]


def plan(tag, commit):
    if (os.environ["GITHUB_REPOSITORY"] != REPOSITORY
            or os.environ["GITHUB_EVENT_NAME"] != "push"
            or os.environ["GITHUB_REF_TYPE"] != "tag"
            or os.environ["GITHUB_REF_PROTECTED"] != "true"):
        raise ValueError("Only a protected tag push in the canonical repository is authorized.")
    branch = urllib.parse.quote(api("")["default_branch"], safe="")
    if api("/branches/" + branch).get("protected") is not True:
        raise ValueError("The default branch must be protected.")
    if api("/compare/" + commit + "..." + branch)["status"] not in ("ahead", "identical"):
        raise ValueError("The tagged source must be an ancestor of the protected default branch.")
    release = release_for(tag)
    if release and not release["draft"]:
        if release.get("immutable") is not True:
            raise ValueError("Enable GitHub immutable releases before publishing firmware.")
        release_asset(release, tag)
        print("source=release")
        return
    run = os.environ["GITHUB_RUN_ID"]
    if not run.isdecimal():
        raise ValueError("Invalid run ID.")
    page = 1
    while True:
        artifacts = api(f"/actions/runs/{run}/artifacts?per_page=100&page={page}")["artifacts"]
        for artifact in artifacts:
            if artifact["name"] == "firmware-bundle" and not artifact["expired"]:
                if (artifact["workflow_run"]["head_sha"] != commit
                        or str(artifact["workflow_run"]["id"]) != run):
                    raise ValueError("Signed artifact does not belong to this source and run.")
                print(f"source=artifact\nartifact_id={artifact['id']}")
                return
        if len(artifacts) < 100:
            break
        page += 1
    if os.environ["GITHUB_RUN_ATTEMPT"] != "1":
        raise ValueError(
            "No retained signed artifact or immutable Release; refusing to sign again. "
            "Recover the exact original signed bundle through the trusted recovery procedure, "
            "or release a new version."
        )
    print("source=build")


def download_asset(asset):
    try:
        return request(api_url(f"/releases/assets/{asset['id']}"), os.environ["GITHUB_TOKEN"],
                       accept="application/octet-stream")
    except urllib.error.HTTPError as error:
        if error.code != 302:
            raise
        location = error.headers["Location"]
        if urllib.parse.urlsplit(location).scheme != "https":
            raise ValueError("Release asset redirect must use HTTPS.") from None
        # GitHub redirects to signed object storage; never forward the API token.
        return request(location, None, accept="application/octet-stream")


def require_immutable_releases():
    # GITHUB_TOKEN lacks Administration: read. Use the scoped token only here.
    token = os.environ.get("FIRMWARE_SETTINGS_TOKEN")
    if not token:
        raise ValueError("Configure FIRMWARE_SETTINGS_TOKEN to check immutable releases.")
    try:
        settings = json.loads(request(api_url("/immutable-releases"), token, statuses=(200,)))
    except (OSError, ValueError) as error:
        raise ValueError("Cannot confirm immutable releases; check repository settings and read access.") from error
    if not isinstance(settings, dict) or settings.get("enabled") is not True:
        raise ValueError("Enable GitHub immutable releases before publishing firmware.")


def publish(tag, commit, bundle, public_key):
    from firmware.bundle import verify

    pem = public_key.read_bytes()

    def checked(data):
        result = verify(data, pem)
        if result["version"] != tag[1:] or result["source_commit"] != commit:
            raise ValueError("Bundle version/source does not match the authorized tag.")
        return result

    candidate = bundle.read_bytes() if bundle.exists() else None
    if candidate is not None:
        checked(candidate)
    release = release_for(tag)
    if release is None:
        if candidate is None:
            raise ValueError("No signed artifact or durable Release bundle.")
        if api("/git/ref/tags/" + tag) is None:
            raise ValueError("The authorized tag must already exist; never create a tag.")
        release = api("/releases", "POST", {
            "tag_name": tag, "target_commitish": commit, "name": f"Firmware {tag[1:]}",
            "draft": True, "prerelease": False,
        })
    if release["draft"]:
        if candidate is None:
            raise ValueError("A draft is not durable; restore this run's signed artifact.")
        if not release["assets"]:
            upload = release["upload_url"].split("{", 1)[0]
            upload += "?" + urllib.parse.urlencode({"name": f"firmware-{tag[1:]}.zip"})
            request(upload, os.environ["GITHUB_TOKEN"], "POST", candidate, "application/zip")
            release = api(f"/releases/{release['id']}")
        if download_asset(release_asset(release, tag)) != candidate:
            raise ValueError("Existing Release asset differs; never overwrite it.")
        require_immutable_releases()
        release = api(f"/releases/{release['id']}", "PATCH", {"draft": False})
    if release.get("immutable") is not True:
        raise ValueError("Enable GitHub immutable releases; refusing Manager delivery of a mutable Release.")
    durable = download_asset(release_asset(release, tag))
    verified = checked(durable)
    if candidate is not None and durable != candidate:
        raise ValueError("Published Release differs from the signed artifact; never overwrite it.")
    url, token = os.environ["MANAGER_FIRMWARE_UPLOAD_URL"], os.environ["MANAGER_FIRMWARE_UPLOAD_TOKEN"]
    parsed = urllib.parse.urlsplit(url)
    if (not token or parsed.path != "/api/ci/firmware-bundles"
            or parsed.query or parsed.fragment or parsed.username or parsed.password
            or (parsed.scheme != "https" and not (
                parsed.scheme == "http" and parsed.hostname == "127.0.0.1"))):
        raise ValueError("Configure the full HTTPS Manager bundle upload endpoint and dedicated token.")
    try:
        receipt = json.loads(request(url, token, "POST", durable, "application/zip",
                                     "application/json", statuses=(200, 201)))
        if (not isinstance(receipt, dict) or receipt.get("bundle") is not True
                or receipt.get("bundle_id") != verified["identity"]
                or receipt.get("sha256") != hashlib.sha256(verified["application"]).hexdigest()
                or receipt.get("version") != verified["version"]
                or receipt.get("source_commit") != verified["source_commit"]):
            raise ValueError("Manager did not acknowledge the published firmware bundle.")
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError(
            "Manager delivery failed; immutable Release retained. Rerun failed jobs to retry "
            "the exact signed bundle (no build/sign needed)."
        ) from error
    print("Immutable firmware bundle published and delivered; no rollout started.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["plan", "publish"])
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--public-key", type=Path)
    args = parser.parse_args()
    try:
        tag = os.environ["GITHUB_REF_NAME"]
        if (len(tag[1:]) > 31 or not re.fullmatch(
                r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", tag)):
            raise ValueError("Expected a stable version tag of at most 31 ASCII bytes.")
        commit = os.environ.get("SOURCE_COMMIT", os.environ["GITHUB_SHA"])
        if not re.fullmatch("[0-9a-f]{40}", commit):
            raise ValueError("Expected a full source commit.")
        if args.command == "plan":
            plan(tag, commit)
        elif args.bundle is None or args.public_key is None:
            raise ValueError("Publication requires --bundle and --public-key.")
        else:
            publish(tag, commit, args.bundle, args.public_key)
    except (ValueError, KeyError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
