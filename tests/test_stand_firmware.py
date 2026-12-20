"""Use espsecure as the host equivalent of IDF's running-key RSA check."""

import ctypes as c
import hashlib
import io
import struct
import unittest

import espsecure
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from esptool import FatalError

from stand_harness import Stand, library
from test_manager_firmware import application, sign
from test_stand_playback import Crystal, MAC, SECOND, START, solid


class Trial(c.Structure):
    _fields_ = [("id", c.c_uint32), ("revision", c.c_uint64), ("mac", c.c_uint8 * 6),
                ("previous_boot", c.c_char * 17), ("boot", c.c_char * 17),
                ("sha256", c.c_char * 65)]


class StandFirmware(unittest.TestCase):
    def test_switch_needs_current_offer_verified_image_and_fallback(self):
        crystal = Crystal(ppm=0)
        crystal.poll(SECOND)
        stand = crystal.stand
        local = crystal.local(2 * SECOND)
        self.assertTrue(stand.release(solid("ff000040", 1), START, local))
        check = stand.lib.stand_trial_switchable
        check.argtypes = [c.c_void_p, c.POINTER(Trial), c.POINTER(Trial), c.c_bool, c.c_bool, c.c_int64]
        check.restype = c.c_bool
        mac = (c.c_uint8 * 6).from_buffer_copy(bytes.fromhex(MAC))
        offer = Trial(7, 1, mac, b"boot-1", b"", b"a" * 64)
        held = Trial.from_buffer_copy(offer)
        self.assertTrue(check(stand.state, c.byref(offer), c.byref(held), True, True, local + SECOND))
        self.assertFalse(check(stand.state, c.byref(offer), c.byref(held), False, True, local + SECOND))
        self.assertFalse(check(stand.state, c.byref(offer), c.byref(held), True, False, local + SECOND))
        for field, wrong in (("id", 8), ("revision", 2), ("previous_boot", b"wrong"), ("sha256", b"b" * 64)):
            bad = Trial.from_buffer_copy(offer)
            setattr(bad, field, wrong)
            self.assertFalse(check(stand.state, c.byref(bad), c.byref(held), True, True, local + SECOND), field)
        stand.identify(local + SECOND)
        self.assertFalse(check(stand.state, c.byref(offer), c.byref(held), True, True, local + SECOND))

    def test_trial_ack_requires_matching_identity_and_current_playback_before_deadline(self):
        crystal = Crystal(ppm=0)
        stand = crystal.stand
        crystal.poll(SECOND)
        local = crystal.local(2 * SECOND)
        self.assertTrue(stand.release(solid("ff000040", 1), START, local))
        check = stand.lib.stand_trial_confirmable
        check.argtypes = [c.c_void_p, c.POINTER(Trial), c.POINTER(Trial), c.c_int64]
        check.restype = c.c_bool
        mac = (c.c_uint8 * 6).from_buffer_copy(bytes.fromhex(MAC))
        proof = Trial(7, 1, mac, b"boot-1", b"boot-2", b"a" * 64)
        ack = Trial(7, 1, mac, b"boot-1", b"boot-2", b"a" * 64)
        self.assertTrue(check(stand.state, c.byref(proof), c.byref(ack), 119_999_999))
        self.assertFalse(check(stand.state, c.byref(proof), c.byref(ack), 120_000_000))
        for field, wrong in (("id", 8), ("revision", 2), ("previous_boot", b"wrong"),
                             ("boot", b"wrong"), ("sha256", b"b" * 64)):
            bad = Trial.from_buffer_copy(ack)
            setattr(bad, field, wrong)
            self.assertFalse(check(stand.state, c.byref(proof), c.byref(bad), local + SECOND), field)
        bad = Trial.from_buffer_copy(ack)
        bad.mac[5] ^= 1
        self.assertFalse(check(stand.state, c.byref(proof), c.byref(bad), local + SECOND))
        same_boot = Trial.from_buffer_copy(proof)
        same_boot.boot = same_boot.previous_boot
        self.assertFalse(check(stand.state, c.byref(same_boot), c.byref(same_boot), local + SECOND))
        stand.identify(local + SECOND)
        self.assertFalse(check(stand.state, c.byref(proof), c.byref(ack), local + SECOND))
        later = local + 20 * SECOND
        self.assertTrue(stand.release(solid("0000ff00", 2), START, later))
        self.assertFalse(check(stand.state, c.byref(proof), c.byref(ack), later + SECOND))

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
        first = application()[32:288]
        second = b"PP-RECOVERY-PROTOCOL-4".ljust(24, b"\0")
        header2 = bytearray(application()[:24])
        header2[1] = 2
        body = bytes(header2) + struct.pack("<II", 0x3c000020, len(first)) + first
        body += struct.pack("<II", 0x3c010000, len(second)) + second
        checksum = 0xef
        for byte in first + second:
            checksum ^= byte
        body += bytes((15 - len(body) % 16) % 16) + bytes([checksum])
        body += hashlib.sha256(body).digest()
        second_segment = sign(body.ljust(4096, b"\xff"), key)
        self.assertTrue(accept(second_segment, len(second_segment),
                               hashlib.sha256(second_segment).hexdigest().encode(), digest, verify))
        legacy = sign(application(recovery=False), key)
        self.assertFalse(accept(legacy, len(legacy), hashlib.sha256(legacy).hexdigest().encode(), digest, verify))
        padding = bytearray(application(size=2048, recovery=False).ljust(4096, b"\xff"))
        padding[3000:3022] = b"PP-RECOVERY-PROTOCOL-4"
        misplaced = sign(bytes(padding), key)
        self.assertFalse(accept(misplaced, len(misplaced), hashlib.sha256(misplaced).hexdigest().encode(), digest, verify))
        header = bytearray(application(recovery=False))
        header[:22] = b"PP-RECOVERY-PROTOCOL-4"
        malformed = []
        for count, length in ((0, 4016), (17, 4016), (1, 0xffffffff),
                              (1, 252), (1, 4017), (2, 4016)):
            body = bytearray(application())
            body[1] = count
            struct.pack_into("<I", body, 28, length)
            if count == 2:
                struct.pack_into("<I", body, 4052, 0xffffffff)
            malformed.append(bytes(body))
        for body in [bytes(header), *malformed]:
            invalid = sign(body, key)
            self.assertFalse(accept(invalid, len(invalid), hashlib.sha256(invalid).hexdigest().encode(),
                                    digest, verify))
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
