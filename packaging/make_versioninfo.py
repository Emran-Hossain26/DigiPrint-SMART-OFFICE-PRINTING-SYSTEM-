"""Generate Windows VERSIONINFO resources (Company, Product, Version, Description, Copyright) for the exes.

Usage: python packaging/make_versioninfo.py   -> writes packaging/generated/version_host.txt and version_client.txt
SignPath's free OSS policy requires identical product name/version metadata on every signed binary.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from shared.constants import APP_VERSION  # noqa: E402

TEMPLATE = '''# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(filevers={tup}, prodvers={tup}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', '{company}'),
      StringStruct('FileDescription', '{desc}'),
      StringStruct('FileVersion', '{ver}'),
      StringStruct('InternalName', '{name}'),
      StringStruct('LegalCopyright', 'Copyright (c) {year} {company}. Licensed under AGPL-3.0.'),
      StringStruct('OriginalFilename', '{name}.exe'),
      StringStruct('ProductName', 'DigiPrint'),
      StringStruct('ProductVersion', '{ver}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
'''


def main() -> None:
    out = ROOT / "packaging" / "generated"
    out.mkdir(exist_ok=True)
    nums = [int(x) for x in re.findall(r"\d+", APP_VERSION)][:4]
    tup = tuple(nums + [0] * (4 - len(nums)))
    for role, desc in (("Host", "DigiPrint Host - shares the office USB printer on the LAN"),
                       ("Client", "DigiPrint Client - sends documents to the office printer")):
        text = TEMPLATE.format(tup=tup, company="DigiSheba BD", desc=desc,
                               ver=".".join(map(str, tup)), name=f"DigiPrint-{role}", year=2026)
        (out / f"version_{role.lower()}.txt").write_text(text, encoding="utf-8")
    print("version info written for", APP_VERSION)


if __name__ == "__main__":
    main()
