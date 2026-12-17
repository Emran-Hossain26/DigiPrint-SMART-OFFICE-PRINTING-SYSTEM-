"""One-time: create the Ed25519 key pair that signs DigiPrint updates.

Private key  -> keys/update_private.pem  (KEEP SECRET, BACK IT UP, never upload to the console server)
Public key   -> printed; paste into shared/constants.py as UPDATE_PUBLIC_KEY
"""
import base64
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

out = Path(__file__).resolve().parent.parent / "keys" / "update_private.pem"
if out.exists():
    sys.exit(f"{out} already exists; refusing to overwrite.")
out.parent.mkdir(exist_ok=True)
key = Ed25519PrivateKey.generate()
out.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
print("UPDATE_PUBLIC_KEY =", repr(base64.b64encode(pub).decode()))
