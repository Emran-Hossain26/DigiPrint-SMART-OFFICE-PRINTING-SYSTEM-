"""Creator console: SQLite store, release by URL (GitHub) with streamed download, Postgres SQL translation."""

import hashlib
import os
import sqlite3

import pytest
from fastapi.testclient import TestClient

import console.app as capp
from console.pgstore import to_pg, with_returning

KEY = "k" * 20
ADMIN = ("creator", "a-long-password")
FILE = b"MZ" + b"installer-bytes" * 5000
GH = "https://github.com/Emran-Hossain26/DigiPrint-SMART-OFFICE-PRINTING-SYSTEM-/releases/download/v1.1.0/DigiPrint-Host-Setup-1.1.0.exe"


class _Resp:
    def __init__(self, status: int, data: bytes) -> None:
        self.status_code = status
        self._data = data

    async def aiter_bytes(self, n: int):
        for i in range(0, len(self._data), n):
            yield self._data[i : i + n]

    async def aclose(self) -> None:
        pass

    async def __aenter__(self) -> "_Resp":
        return self

    async def __aexit__(self, *a) -> None:
        pass


class _FakeHttp:
    """Stands in for httpx.AsyncClient: serves FILE for the GitHub URL, 404 for anything else."""

    def __init__(self, **kw) -> None:
        pass

    def _resp(self, url: str) -> _Resp:
        return _Resp(200, FILE) if url == GH else _Resp(404, b"")

    def stream(self, method: str, url: str) -> _Resp:
        return self._resp(url)

    def build_request(self, method: str, url: str) -> str:
        return url

    async def send(self, req: str, stream: bool = False) -> _Resp:
        return self._resp(req)

    async def aclose(self) -> None:
        pass


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(capp, "verify_release_signature", lambda role, version, sha, sig, *a: sig == "good")
    # TEST_DATABASE_URL=postgresql://... runs the same tests against a real Postgres (tables are emptied first)
    pg = os.environ.get("TEST_DATABASE_URL", "")
    if pg:
        from console.pgstore import PgStore

        st = PgStore(pg)
        for t in ("devices", "releases", "feedback", "users", "sessions", "settings", "newsletters"):
            st.run(f"DELETE FROM {t}")
    app = capp.create_app(db_path=None if pg else tmp_path / "c.db", database_url=pg, admin_user=ADMIN[0], admin_password=ADMIN[1],
                          registration_key=KEY, data_dir=tmp_path, http_client=_FakeHttp)
    c = TestClient(app)
    assert c.post("/api/admin/login", json={"username": ADMIN[0], "password": ADMIN[1]}).status_code == 200
    return c


H = {"X-Registration-Key": KEY}


def _publish(c, **over):
    data = {"role": "host", "version": "1.1.0", "notes": "n", "signature": "good", "url": GH}
    data.update(over)
    return c.post("/api/admin/releases", data=data)


def test_checkin_and_devices(client):
    body = {"install_id": "a" * 20, "role": "host", "version": "1.0.0", "pc_name": "PC1"}
    assert client.post("/api/v1/checkin", json=body, headers=H).status_code == 200
    assert client.post("/api/v1/checkin", json=body, headers=H).status_code == 200
    d = client.get("/api/admin/devices").json()
    assert d["totals"] == {"hosts": 1, "clients": 0, "online": 1}
    assert d["devices"][0]["checkins"] == 2


def test_health_is_public(client):
    assert client.get("/health").json() == {"ok": True}


def test_key_required(client):
    assert client.post("/api/v1/checkin", json={}).status_code == 403


def test_release_from_github_url_is_hashed_and_streamed(client):
    r = _publish(client)
    assert r.status_code == 200, r.text
    assert r.json()["sha256"] == hashlib.sha256(FILE).hexdigest()
    info = client.get("/api/v1/update", params={"role": "host", "version": "1.0.0"}, headers=H).json()
    assert info["available"] and info["version"] == "1.1.0" and info["size"] == len(FILE)
    dl = client.get(info["download_path"], headers=H)
    assert dl.status_code == 200 and dl.content == FILE
    # the already-current app sees nothing new
    assert client.get("/api/v1/update", params={"role": "host", "version": "1.1.0"}, headers=H).json() == {"available": False}


def test_release_rejects_foreign_url_bad_signature_and_duplicates(client):
    assert _publish(client, url="https://evil.example.com/releases/download/x.exe").status_code == 422
    assert _publish(client, url=GH.replace("v1.1.0", "v9")).status_code == 422  # upstream 404
    assert _publish(client, signature="bad").status_code == 422
    assert client.get("/api/admin/releases").json()["releases"] == []
    assert _publish(client).status_code == 200
    assert _publish(client).status_code == 409


def test_release_by_file_upload_still_works(client):
    r = client.post("/api/admin/releases", data={"role": "client", "version": "2.0.0", "signature": "good"},
                    files={"file": ("setup.exe", FILE, "application/octet-stream")})
    assert r.status_code == 200
    info = client.get("/api/v1/update", params={"role": "client", "version": "1.0.0"}, headers=H).json()
    assert client.get(info["download_path"], headers=H).content == FILE


def test_release_needs_url_or_file(client):
    assert client.post("/api/admin/releases", data={"role": "host", "version": "1.2.0", "signature": "good"}).status_code == 422


def test_old_sqlite_db_gets_the_url_column(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE releases(id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT, version TEXT, notes TEXT, mandatory INTEGER DEFAULT 0, filename TEXT, sha256 TEXT, size INTEGER, signature TEXT, published INTEGER DEFAULT 1, created REAL)")
    con.commit()
    con.close()
    store = capp.ConsoleStore(db)
    cols = {r["name"] for r in store.rows("PRAGMA table_info(releases)")}
    assert "url" in cols


def test_sqlite_sql_translates_for_postgres():
    assert to_pg("SELECT * FROM x WHERE a=? AND b=?") == "SELECT * FROM x WHERE a=%s AND b=%s"
    assert to_pg("SELECT * FROM x WHERE a LIKE '50%'") == "SELECT * FROM x WHERE a LIKE '50%%'"
    sql, ret = with_returning("INSERT INTO feedback(a) VALUES(%s)")
    assert ret and sql.endswith("RETURNING id")
    sql, ret = with_returning("INSERT INTO devices(a) VALUES(%s)")
    assert not ret and "RETURNING" not in sql
    assert with_returning("SELECT 1")[1] is False
