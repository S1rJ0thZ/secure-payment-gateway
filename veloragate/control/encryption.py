# Encryption tools
#
# - Use AES-256-GCM to encrypt our card details
#
# encryption.py


import os
import base64
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


# Card Encryption Object
class CardVaultEncryption:
    def __init__(self, key_bytes:bytes = None):
        '''
        Initialize with a 256-bit (32-byte) key
        '''
        if not isinstance(key_bytes, bytes):
            raise TypeError("AES-256 key must be a bytes object")

        # Check if key exists
        if key_bytes:
            # Check number of bytes in the key
            if len(key_bytes) != 32:
                raise ValueError("AES-256 key must be exactly 32 bytes")

            self.key = key_bytes
        else:
            # If key don't exist, we generate our own key
            self.key = AESGCM.generate_key(bit_length=256)

        # Load the key into the AESGCM object
        self.aesgcm = AESGCM(self.key)


    # Methods

    # Encryption function
    def encrypt_pan(self, plain_pan:str) -> str:
        # Transform to bytes object
        data = plain_pan.encode('utf-8')

        # Generate fresh nonce / IV (12 bytes / 96-bits) for each encryption
        nonce = os.urandom(12)

        # Encrypt to get ciphertext + Auth tag (Tag appended to the end)
        #   For each block:
        #       1) Encrypt the IV + Counter with secret key --> keystream
        #       2) plaintext XOR keystream
        ciphertext_and_tag = self.aesgcm.encrypt(nonce, data, associated_data=None)

        # Concat Nonce with Ciphertext + Tag
        payload = nonce + ciphertext_and_tag

        # Base-64 encode for DB storage (not unicode safe as it requires strict structural rules)
        payload = base64.b64encode(payload).decode('utf-8')

        return payload


    # Decryption function
    def decrypt_pan(self, payload:str) -> str:
        # Transform to bytes object and decode base64 payload
        raw_payload = base64.b64decode(payload.encode('utf-8'))

        # Extract the nonce and remaining ciphertext + tag
        nonce = raw_payload[0:12]       # First 12 bytes
        ciphertext_and_tag = raw_payload[12:]       # Remaining bytes

        # Decrypt and verify
        decrypted_bytes = self.aesgcm.decrypt(nonce, ciphertext_and_tag, associated_data=None)

        # transform back to string and return
        return decrypted_bytes.decode('utf-8')

    

