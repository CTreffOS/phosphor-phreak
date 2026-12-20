import ctypes
import ctypes.util
import hashlib
import hmac
import http.client
import re
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from stand_name import stand_label


class TargetsChanged(ValueError):
    def __init__(self, approved, current):
        super().__init__("Reachable stands changed. Review the release targets again.")
        self.missing = sorted(set(approved) - set(current))
        self.returned = sorted(set(current) - set(approved))


def reachable_targets(targets, snapshot, reachable):
    return [mac for mac in targets if mac in snapshot and reachable(snapshot[mac])]


def validate_targets(targets, current, snapshot, allow_missing):
    if len(targets) > 35:
        for mac in targets:
            if mac in snapshot:
                version = snapshot[mac].version
                parts = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
                if not parts or tuple(map(int, parts.groups())) < (0, 3, 2):
                    raise ValueError(
                        f"{stand_label(mac, version)} runs firmware {version}. "
                        "Shows with more than 35 places require firmware 0.3.2 or newer."
                    )
    missing = set(targets) - set(current)
    if missing and not allow_missing:
        names = [stand_label(mac, snapshot[mac].version if mac in snapshot else None)
                 for mac in sorted(missing)]
        raise ValueError("Not recently seen: " + ", ".join(names))
    minimum = min(2, len(targets))
    if len(current) < minimum:
        raise ValueError(f"Need {minimum} reachable assigned stands.")


@dataclass(frozen=True)
class Node:
    mac: str
    host: str
    version: str
    live: int
    released: int
    staged: int
    playing: bool
    level: int
    token: str
    setting: int
    incompatible: bool
    boot: str
    build: str
    fingerprint: str
    seen: float


def presence(key, packet, host):
    try:
        data, sig = packet.rsplit(b" ", 1)
        if not hmac.compare_digest(
            hmac.digest(key, data, "sha256").hex().encode(), sig
        ):
            return None
        (
            magic,
            mac,
            version,
            live,
            released,
            staged,
            sync,
            level,
            token,
            setting,
            incompatible,
            boot,
            build,
            fingerprint,
        ) = data.decode("ascii").split()
        if (
            magic != "PP1"
            or not re.fullmatch("[0-9a-f]{12}", mac)
            or not re.fullmatch("[0-9a-f]{32}", token)
        ):
            return None
        return Node(
            mac,
            host,
            version,
            int(live),
            int(released),
            int(staged),
            sync == "1",
            int(level),
            token,
            int(setting),
            incompatible == "1",
            boot,
            build,
            fingerprint,
            time.monotonic(),
        )
    except (ValueError, UnicodeError):
        return None


class Fleet:
    def __init__(self, key, port=40403, http_port=80):
        self._verified_firmware = None
        self.key, self.nodes = key, {}
        self.http_port = http_port
        self.cv = threading.Condition()
        self.closed = False
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("", port))
        self.sock.settimeout(0.5)
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        while not self.closed:
            try:
                packet, (host, _) = self.sock.recvfrom(512)
            except TimeoutError:
                continue
            except OSError:
                return
            node = presence(self.key, packet, host)
            if node:
                with self.cv:
                    self.nodes[node.mac] = node
                    self.cv.notify_all()

    def close(self):
        self.closed = True
        self.sock.close()

    def snapshot(self):
        with self.cv:
            return self.nodes.copy()

    def wait(self, mac, predicate, timeout=8):
        with self.cv:
            if not self.cv.wait_for(
                lambda: (
                    mac in self.nodes
                    and predicate(self.nodes[mac])
                    and time.monotonic() - self.nodes[mac].seen < 4
                ),
                timeout,
            ):
                raise ValueError(f"{mac}: no recent confirmation.")
            return self.nodes[mac]

    def command(self, mac, path, body=b"", timeout=12):
        n = self.wait(mac, lambda _: True)
        digest = hashlib.sha256(body).hexdigest()
        signed = f"{n.token} {path} {digest}".encode()
        headers = {
            "X-Token": n.token,
            "X-Hash": digest,
            "X-Auth": hmac.digest(self.key, signed, "sha256").hex(),
        }
        conn = http.client.HTTPConnection(n.host, self.http_port, timeout=timeout)
        try:
            if path == "/ota":
                body = ota_cipher(self.key, n.token, body)
            conn.request("POST", path, body, headers)
            reply = conn.getresponse()
            text = reply.read(512).decode()
            if reply.status != 200 or (path != "/ota" and text != digest):
                raise ValueError(f"{mac}: {reply.status} {text}")
        finally:
            conn.close()
        if path != "/ota":
            self.wait(mac, lambda x: x.token != n.token)

    def install_firmware(self, blob, *, test_device=None, places=(), progress):
        """Confirm an exact image on one playing stand before distributing it."""
        version = firmware_version(blob)
        digest = hashlib.sha256(blob).digest()
        build = blob[176:208]
        if test_device:
            targets = [test_device]
        else:
            if not self._verified_firmware or self._verified_firmware[0] != digest:
                raise ValueError("Test this exact image on one stand first.")
            targets = [
                p.get("device")
                for p in places
                if p["active"] and p.get("device") != self._verified_firmware[1]
            ]
            if not all(targets):
                raise ValueError("Assign every included place first.")
        for mac in targets:
            before = self.wait(mac, lambda _: True)
            if not before.playing or not before.live:
                raise ValueError(
                    f"{mac}: release a working show before firmware testing."
                )
            progress(f"Installing {version} on {mac}…")
            self.command(mac, "/ota", blob, 90)
            self.wait(
                mac,
                lambda n, before=before: (
                    n.boot != before.boot
                    and n.build == build.hex()
                    and n.version == version
                    and n.playing
                    and n.live == before.live
                ),
                75,
            )
            self.command(mac, "/confirm", build)
        if test_device:
            self._verified_firmware = digest, test_device
        return f"Firmware {version} verified on {len(targets)} device(s)."

    def reachable(self, node):
        return time.monotonic() - node.seen < 4

    def rollout(self, blob, targets, allow_missing, progress, *, approved=None,
                delivery=None, before_activation=None):
        rev = blob[4:12]
        def check_targets():
            snapshot = self.snapshot()
            current = reachable_targets(targets, snapshot, self.reachable)
            if approved is not None and set(current) != set(approved):
                raise TargetsChanged(approved, current)
            validate_targets(targets, current, snapshot, allow_missing)
            return current, snapshot

        reachable, snapshot = check_targets()
        version = int.from_bytes(rev, "little")
        outcomes = {} if delivery is None else delivery
        outcomes.update(dict.fromkeys(targets, "Not contacted"))
        try:
            for i, mac in enumerate(reachable, 1):
                progress(f"Staging {i}/{len(reachable)}: {stand_label(mac, snapshot[mac].version)}")
                outcomes[mac] = "Staging unconfirmed"
                self.command(mac, "/stage", blob)
                self.wait(mac, lambda n: n.staged == version)
                outcomes[mac] = "Staged only"
        except (ValueError, OSError, http.client.HTTPException):
            check_targets()
            raise

        def commit(mac):
            try:
                if self.snapshot()[mac].released != version:
                    self.command(mac, "/release", rev)
                self.wait(mac, lambda n: n.released == version)
            except (ValueError, OSError, http.client.HTTPException):
                return False
            return True

        check_targets()
        progress(f"Activating release on {len(reachable)} devices…")
        if before_activation:
            before_activation(reachable)
        check_targets()
        outcomes.update(dict.fromkeys(reachable, "Activation unconfirmed"))
        with ThreadPoolExecutor(max_workers=len(reachable)) as pool:
            results = dict(zip(reachable, pool.map(commit, reachable)))
        if delivery is not None:
            delivery.update({mac: "Release confirmed" if confirmed else "Activation unconfirmed"
                             for mac, confirmed in results.items()})
            delivery.update({mac: "Not contacted" for mac in targets if mac not in results})
        elif not all(results.values()):
            raise ValueError("Activation unconfirmed. Check playback reports.")
        return sum(results.values())


def revision(fleet):
    return max(
        time.time_ns() // 1000,
        max(
            (
                max(n.released, n.staged, n.setting) + 1
                for n in fleet.snapshot().values()
            ),
            default=1,
        ),
    )


def firmware_version(blob):
    if (
        len(blob) < 208
        or len(blob) > 0x1E0000
        or blob[0] != 0xE9
        or struct.unpack_from("<H", blob, 12)[0] != 5
        or blob[32:36] != b"\x32\x54\xcd\xab"
    ):
        raise ValueError(
            "Select an ESP32-C3 OTA application .bin (not a merged USB image)."
        )
    if blob[80:112].split(b"\0")[0] != b"phosphor_phreak":
        raise ValueError("Not a Phosphor Phreak firmware image.")
    return blob[48:80].split(b"\0")[0].decode("ascii")


def ota_cipher(key, token, data):
    """AES-256-CTR; each accepted challenge has an independent HMAC-derived key."""
    candidates = [ctypes.util.find_library("crypto")]
    candidates += [
        "libcrypto.so.3",
        "/opt/homebrew/opt/openssl@3/lib/libcrypto.3.dylib",
        "/usr/local/opt/openssl@3/lib/libcrypto.3.dylib",
        "libcrypto.3.dylib",
    ]
    c = None
    for candidate in candidates:
        if not candidate:
            continue
        try:
            c = ctypes.CDLL(candidate)
            break
        except OSError:
            pass
    if c is None:
        raise OSError("Could not load OpenSSL libcrypto")
    ptr = ctypes.c_void_p
    c.EVP_CIPHER_CTX_new.restype = ptr
    c.EVP_aes_256_ctr.restype = ptr
    c.EVP_EncryptInit_ex.argtypes = [ptr, ptr, ptr, ptr, ptr]
    c.EVP_EncryptUpdate.argtypes = [
        ptr,
        ptr,
        ctypes.POINTER(ctypes.c_int),
        ptr,
        ctypes.c_int,
    ]
    c.EVP_CIPHER_CTX_free.argtypes = [ptr]
    secret = hmac.digest(key, ("ota-encryption " + token).encode(), "sha256")
    ctx = c.EVP_CIPHER_CTX_new()
    if not ctx:
        raise MemoryError
    try:
        out = ctypes.create_string_buffer(len(data) + 16)
        written = ctypes.c_int()
        if (
            c.EVP_EncryptInit_ex(ctx, c.EVP_aes_256_ctr(), None, secret, bytes(16)) != 1
            or c.EVP_EncryptUpdate(ctx, out, ctypes.byref(written), data, len(data))
            != 1
            or written.value != len(data)
        ):
            raise ValueError("Could not encrypt firmware transfer.")
        return out.raw[: written.value]
    finally:
        c.EVP_CIPHER_CTX_free(ctx)
