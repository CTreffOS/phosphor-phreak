"""Use espsecure as the host equivalent of IDF's running-key RSA check."""

import ctypes as c
import io
import unittest

import espsecure
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from esptool import FatalError

from stand_harness import library
from test_manager_firmware import application, sign


class StandFirmware(unittest.TestCase):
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
