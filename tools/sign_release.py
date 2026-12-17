"""Sign an installer so apps will accept it as an update.

usage: python tools/sign_release.py <host|client> <version> <path-to-Setup.exe> [private_key.pem]
Paste the printed signature into the console's "Upload release" form.
"""
import base64
import hashlib
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization

if len(sys.argv) < 4:
    sys.exit(__doc__)
role, version, exe = sys.argv[1], sys.argv[2], Path(sys.argv[3])
pem = Path(sys.argv[4]) if len(sys.argv) > 4 else Path(__file__).resolve().parent.parent / "keys" / "update_private.pem"
h = hashlib.sha256()
with exe.open("rb") as f:
    for chunk in iter(lambda: f.read(1 << 20), b""):
        h.update(chunk)
key = serialization.load_pem_private_key(pem.read_bytes(), password=None)
sig = key.sign(f"{role}|{version}|{h.hexdigest()}".encode())
print("sha256   :", h.hexdigest())
print("signature:", base64.b64encode(sig).decode())
