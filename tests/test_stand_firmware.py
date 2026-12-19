"""Use espsecure as the host equivalent of IDF's running-key RSA check."""

import ctypes as c
import hashlib
import io
import unittest

import espsecure
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from esptool import FatalError

from stand_harness import library
from test_manager_firmware import application, sign


class StandFirmware(unittest.TestCase):
    def test_trial_expiry_is_at_120_seconds_from_boot(self):
        expired = library().stand_trial_expired
        expired.argtypes = [c.c_int64]
        expired.restype = c.c_bool
        self.assertFalse(expired(119_999_999))
        self.assertTrue(expired(120_000_000))
        self.assertTrue(expired(120_000_001))

    def test_download_requires_the_entire_offered_hash_and_trusted_signature(self):
        key = rsa.generate_private_key(65537, 3072)
        pem = key.public_key().public_bytes(serialization.Encoding.PEM,
                                            serialization.PublicFormat.SubjectPublicKeyInfo)
        signature = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.c_size_t)
        hash_image = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.c_size_t, c.c_void_p)
        @signature
        def verify(data, size):
            try:
                espsecure.verify_signature_v2(False, None, io.BytesIO(pem), io.BytesIO(c.string_at(data, size)))
            except FatalError:
                return False
            return True
        @hash_image
        def digest(data, size, out):
            c.memmove(out, hashlib.sha256(c.string_at(data, size)).digest(), 32)
            return True
        accept = library().stand_verify_download
        accept.argtypes = [c.c_char_p, c.c_size_t, c.c_char_p, hash_image, signature]
        accept.restype = c.c_bool
        image = sign(application(), key)
        expected = hashlib.sha256(image).hexdigest().encode()
        self.assertTrue(accept(image, len(image), expected, digest, verify))
        self.assertFalse(accept(image, len(image), b"0" * 64, digest, verify))
        altered = image[:100] + b"!" + image[101:]
        self.assertFalse(accept(altered, len(altered), hashlib.sha256(altered).hexdigest().encode(), digest, verify))

    def test_only_one_trusted_signed_application_is_accepted(self):
        key = rsa.generate_private_key(65537, 3072)
        pem = key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        check = c.CFUNCTYPE(c.c_bool, c.c_void_p, c.c_size_t)

        @check
        def verify(data, size):
            try:
                espsecure.verify_signature_v2(False, None, io.BytesIO(pem),
                                              io.BytesIO(c.string_at(data, size)))
            except FatalError:
                return False
            return True

        accept = library().stand_verify_firmware
        accept.argtypes = [c.c_char_p, c.c_size_t, check]
        accept.restype = c.c_bool
        image = sign(application(), key)
        self.assertTrue(accept(image, len(image), verify))
        for invalid in (
            application(), image[:120] + b"!" + image[121:],
            sign(application(), rsa.generate_private_key(65537, 3072)),
            image[:-1] + b"!", image[:-1], image + bytes(4096),
            sign(application(project=b"other"), key), sign(application(chip=2), key),
        ):
            self.assertFalse(accept(invalid, len(invalid), verify))
