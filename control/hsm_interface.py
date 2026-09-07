# HSM INTERFACE
#
# High level HSM abstraction to interact with it
# it uses the PKCS11 library uner the hood which is a
# python wrapper for the PyKCS11 library.

from base64 import b64decode, b64encode
from datetime import datetime, timedelta
from os import urandom
import sys
import uuid
from xxlimited import Str
import PyKCS11
import PyKCS11.LowLevel


class HSM_INT:
    """
    HSM INTERFACE

    High level HSM abstraction to interact with it
    it uses the PKCS11 library uner the hood which is a
    python wrapper for the PyKCS11 library.
    """

    @staticmethod
    def convert2tupleofInt(data: str | bytes | tuple[int] | None) -> tuple[int]:
        if data is None:
            return None
        elif isinstance(data, tuple) and all(isinstance(x, int) for x in data):
            return data
        elif isinstance(data, str):
            return tuple(data.encode("utf-8"))
        elif isinstance(data, bytes):
            return tuple(data)
        else:
            raise ValueError("Invalid data type")

    @staticmethod
    def convert2str(data: tuple[int]) -> str:
        if data is None:
            return None
        elif isinstance(data, tuple) and all(isinstance(x, int) for x in data):
            return bytes(data).decode("utf-8")
        else:
            raise ValueError("Invalid data type")

    def __init__(self, pin: str, slot_n: int, so_path: str = None):
        """
        loads the original pykcs11 shared object and logins to an HSM.
        This object will automatically close the session and logout when it is deleted.

        :in pin: pin number string to login to the HSM
        :in slot_n: slot number to use
        :in so_path: path to the shared object file. If not provided the environment variable 'PYKCS11LIB' should be set.
        """
        try:
            self.pkcs11so = PyKCS11.PyKCS11Lib()
            self.pkcs11so.load(so_path)
            slot = self.pkcs11so.getSlotList(tokenPresent=True)[
                slot_n
            ]  # get 1st slot available
            self.session = self.pkcs11so.openSession(
                slot,
                PyKCS11.PyKCS11.LowLevel.CKF_RW_SESSION,
            )
            self.session.login(pin)
        except Exception:
            pass  # errors out if user alredy logged in

    @staticmethod
    def get_AES_key_template(
        key_id: tuple[int] = None, label: str = None, secret_key: bytes = None
    ) -> list[tuple]:
        """
        Outputs a PKCS11 key template for an AES key.
        Date validity of key is checked.

        :in label: label for the key
        :in secret_key: secret key to use for the key value attribute
        """
        template = [
            (PyKCS11.LowLevel.CKA_CLASS, PyKCS11.LowLevel.CKO_SECRET_KEY),
            (PyKCS11.LowLevel.CKA_KEY_TYPE, PyKCS11.LowLevel.CKK_AES),
            (PyKCS11.LowLevel.CKA_TOKEN, PyKCS11.LowLevel.CK_TRUE),
            (PyKCS11.LowLevel.CKA_ENCRYPT, PyKCS11.LowLevel.CK_TRUE),
            (PyKCS11.LowLevel.CKA_DECRYPT, PyKCS11.LowLevel.CK_TRUE),
            (PyKCS11.LowLevel.CKA_MODIFIABLE, PyKCS11.LowLevel.CK_TRUE),
            # (PyKCS11.LowLevel.CKA_ALWAYS_SENSITIVE, PyKCS11.LowLevel.CK_FALSE),
            # (PyKCS11.LowLevel.CKA_NEVER_EXTRACTABLE, PyKCS11.LowLevel.CK_FALSE),
            # (PyKCS11.LowLevel.CKA_START_DATE, datetime.now().strftime("%Y%m%d")),
            # (
            #     PyKCS11.LowLevel.CKA_END_DATE,
            #     (datetime.now() + timedelta(days=3)).strftime("%Y%m%d"),
            # ),
        ]
        if key_id is not None:
            template.append(
                (
                    PyKCS11.LowLevel.CKA_ID,
                    key_id,
                )
            )
        if label is not None:
            template.append((PyKCS11.LowLevel.CKA_LABEL, label))
        if secret_key is not None:
            template.append((PyKCS11.LowLevel.CKA_VALUE, secret_key))
        return template

    def get_AES_key(
        self, key_id: str | bytes | tuple[int] = None, label: str = None, n: int = 1
    ) -> list[PyKCS11.LowLevel.CK_OBJECT_HANDLE]:
        """
        Pulls an AES key out of the HSM usign `get_aes_key_template` as template.
        Univocity of key_id is assumed across key labels.
        Returns None if key not found.

        :in key_id: label for the key
        """
        # Assume will only have 1 key per key_id
        aes_keys = self.session.findObjects(
            HSM_INT.get_AES_key_template(HSM_INT.convert2tupleofInt(key_id), label)
        )
        return aes_keys[:n] if len(aes_keys) >= 1 else None

    def store_AES_key(
        self,
        key_id: str | bytes | tuple[int] = str(uuid.uuid4()),
        label: str = "undefined",
        secret_key: bytes | tuple[int] = urandom(32),
    ) -> PyKCS11.LowLevel.CK_OBJECT_HANDLE:
        """
        Creates an AES template for key and stores it.
        Returns the object handle.

        :in secret_key: bytes of key value.
        :in key_id: unique string for key, usually key_id.
        :in label: unique string for key, usually key_id.

        """
        return self.session.createObject(
            HSM_INT.get_AES_key_template(
                HSM_INT.convert2tupleofInt(key_id),
                label,
                secret_key,
            )
        )

    def get_id_out_of_key_object(
        self, key_handle: PyKCS11.LowLevel.CK_OBJECT_HANDLE
    ) -> str:
        return HSM_INT.convert2str(
            self.session.getAttributeValue(key_handle, [PyKCS11.LowLevel.CKA_ID])[0]
        )

    def set_id_of_key_object(
        self, key_handle: PyKCS11.LowLevel.CK_OBJECT_HANDLE, new_id: str
    ) -> str:
        self.session.setAttributeValue(
            key_handle, [(PyKCS11.LowLevel.CKA_ID, HSM_INT.convert2tupleofInt(new_id))]
        )
        return key_handle

    def get_label_out_of_key_object(
        self, key_handle: PyKCS11.LowLevel.CK_OBJECT_HANDLE
    ) -> str:
        return self.session.getAttributeValue(key_handle, [PyKCS11.LowLevel.CKA_LABEL])[
            0
        ]

    def get_value_out_of_key_object(
        self, key_handle: PyKCS11.LowLevel.CK_OBJECT_HANDLE
    ) -> bytes:
        return self.session.getAttributeValue(key_handle, [PyKCS11.LowLevel.CKA_VALUE])[
            0
        ]

    def set_protect_of_key_object(
        self, key_handle: PyKCS11.LowLevel.CK_OBJECT_HANDLE, protect: bool = True
    ) -> bytes:
        if protect:
            self.session.setAttributeValue(
                key_handle,
                [
                    (PyKCS11.LowLevel.CKA_SENSITIVE, PyKCS11.LowLevel.CK_TRUE),
                    (PyKCS11.LowLevel.CKA_EXTRACTABLE, PyKCS11.LowLevel.CK_FALSE),
                ],
            )
        else:
            self.session.setAttributeValue(
                key_handle,
                [
                    (PyKCS11.LowLevel.CKA_SENSITIVE, PyKCS11.LowLevel.CK_FALSE),
                    (PyKCS11.LowLevel.CKA_EXTRACTABLE, PyKCS11.LowLevel.CK_TRUE),
                ],
            )
        return key_handle

    def AES_encrypt(
        self,
        aes_key: PyKCS11.LowLevel.CK_OBJECT_HANDLE,
        plaintext: bytes,
        iv: bytes = None,
        aad: bytes = None,
    ) -> str:
        """
        Instruct HSM to AES_GCM encrypt using provided input info.
        Returns packed ciphertext as base64 string.
        """
        if iv is None:
            iv = urandom(12)
        if aad is None:
            aad = urandom(16)
        payload = bytearray()
        ct = bytearray(
            self.session.encrypt(
                aes_key,
                plaintext,
                PyKCS11.AES_GCM_Mechanism(iv=iv, aad=aad, tagBits=96),
            )
        )

        # packing like usual
        payload.extend(bytes([1]))
        payload.extend(iv)
        payload.extend(aad)
        payload.extend(self.get_label_out_of_key_object(aes_key).encode("utf-8"))
        payload.extend(ct)  # ciphertext + tag
        payload = b64encode(payload).decode("ascii")
        return payload

    def AES_decrypt(
        self, aes_key: PyKCS11.LowLevel.CK_OBJECT_HANDLE, payload: bytes
    ) -> bytes:
        """
        Instruct HSM to AES decrypt using provided input info.
        chiphertext is packed.
        Returns decrypted plaintext.
        """
        iv = payload[:12]
        aad = payload[12:28]
        key_uuid = payload[28:60]
        ct = payload[60:]  # ciphertext + tag
        plaintext = bytearray(  # TODO: missing integrity check on tag
            self.session.decrypt(
                aes_key,
                ct,
                PyKCS11.AES_GCM_Mechanism(iv=iv, aad=aad, tagBits=96),
            )
        )
        return plaintext

    def __del__(self):
        self.session.logout()
        self.session.closeSession()
