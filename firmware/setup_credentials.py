import hmac


def load_key(path):
    key = bytes.fromhex(path.read_text().strip())
    if len(key) != 32:
        raise ValueError("Expected a 32-byte fleet key.")
    return key


def setup_password(key, mac):
    return hmac.digest(key, ("wifi-setup:" + mac).encode(), "sha256")[:8].hex()
