"""Adatforrás: a Google táblák olvasása service accounttal, vagy mintafájlokból teszteléshez."""

from __future__ import annotations

import json
import os
import unicodedata
from pathlib import Path
from urllib.parse import quote

SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]


def _kulcs(s: str) -> str:
    return unicodedata.normalize("NFC", s).strip().upper()


class GoogleForras:
    def __init__(self, service_account_json: str):
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account

        info = json.loads(service_account_json)
        cred = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
        self.s = AuthorizedSession(cred)
        self._lapok: dict[str, dict[str, str]] = {}

    def _lapnevek(self, tabla: str) -> dict[str, str]:
        if tabla not in self._lapok:
            r = self.s.get(
                f"https://sheets.googleapis.com/v4/spreadsheets/{tabla}",
                params={"fields": "sheets.properties.title"},
                timeout=30,
            )
            r.raise_for_status()
            nevek = [x["properties"]["title"] for x in r.json()["sheets"]]
            self._lapok[tabla] = {_kulcs(n): n for n in nevek}
        return self._lapok[tabla]

    def lap(self, tabla: str, lapnev: str, tartomany: str) -> list[list[str]] | None:
        valodi = self._lapnevek(tabla).get(_kulcs(lapnev))
        if valodi is None:
            return None
        rng = quote(f"'{valodi}'!{tartomany}", safe="")
        r = self.s.get(
            f"https://sheets.googleapis.com/v4/spreadsheets/{tabla}/values/{rng}",
            timeout=30,
        )
        r.raise_for_status()
        return r.json().get("values", [])


class MintaForras:
    """Tesztelés: a tests/minta mappában lévő <ev>_<LAP>.json fájlokat olvassa (a tábla helyett az évet adjuk át)."""

    def __init__(self, mappa: str):
        self.mappa = Path(mappa)

    def lap(self, tabla: str, lapnev: str, tartomany: str) -> list[list[str]] | None:
        nev = unicodedata.normalize("NFKD", _kulcs(lapnev)).encode("ascii", "ignore").decode()
        f = self.mappa / f"{tabla}_{nev}.json"
        if not f.exists():
            return None
        return json.loads(f.read_text(encoding="utf-8"))["values"]


def forras_kornyezetbol(minta: str | None = None):
    if minta:
        return MintaForras(minta)
    sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT")
    if not sa:
        raise SystemExit("Hiányzik a GOOGLE_SERVICE_ACCOUNT környezeti változó (a service account JSON kulcsa).")
    return GoogleForras(sa)
