#!/usr/bin/env python3
"""Vendor-side licence tooling for dedicated deployments (Ed25519).

    python ops/license_tool.py keygen --out vendor_key            # writes vendor_key.private / vendor_key.public
    python ops/license_tool.py sign --key vendor_key.private --customer "Acme Bank" \
        --expires 2027-12-31 --max-users 250 --out license.json

The customer installs license.json (Administration → Licence, or LICENSE_FILE) and configures the public key as
LICENSE_PUBLIC_KEY. Verification is fully offline. Keep the private key out of customer environments.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def canonical(payload: dict) -> bytes:  # must match app.services.platform.canonical
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def keygen(args) -> None:
    key = Ed25519PrivateKey.generate()
    raw_priv = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    raw_pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    priv, pub = Path(f"{args.out}.private"), Path(f"{args.out}.public")
    priv.write_text(base64.b64encode(raw_priv).decode())
    priv.chmod(0o600)
    pub.write_text(base64.b64encode(raw_pub).decode())
    print(f"private key: {priv} (keep secret)\npublic key:  {pub}\nLICENSE_PUBLIC_KEY={pub.read_text()}")


def sign(args) -> None:
    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(Path(args.key).read_text().strip()))
    expires = datetime.fromisoformat(args.expires).replace(tzinfo=timezone.utc)
    payload = {
        "license_id": str(uuid.uuid4()), "customer": args.customer, "issued_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": expires.isoformat(), "max_users": args.max_users,
        "features": {f: True for f in (args.features.split(",") if args.features else [])},
    }
    blob = {"payload": payload, "signature": base64.b64encode(key.sign(canonical(payload))).decode()}
    Path(args.out).write_text(json.dumps(blob, indent=2))
    print(f"licence written to {args.out} for {args.customer}, expires {expires.date()}")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--out", default="vendor_key")
    s = sub.add_parser("sign")
    s.add_argument("--key", required=True)
    s.add_argument("--customer", required=True)
    s.add_argument("--expires", required=True, help="YYYY-MM-DD")
    s.add_argument("--max-users", type=int, default=None)
    s.add_argument("--features", default="", help="comma separated feature flags")
    s.add_argument("--out", default="license.json")
    args = p.parse_args(argv)
    {"keygen": keygen, "sign": sign}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
