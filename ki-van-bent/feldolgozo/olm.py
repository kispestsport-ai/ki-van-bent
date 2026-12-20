"""Az OLM Monitor oldalának (kártyás be- és kilépések) kiolvasása.

A program háttérben futó böngészővel bejelentkezik az onlinemunkaido.hu oldalra,
megnyitja a Jelenlétek, Monitor nézetet, és addig lapoz, amíg a megadott időnél
régebbi bejegyzést nem talál. Az OLM-ben semmit nem módosít.

Környezeti változók: OLM_EMAIL, OLM_JELSZO.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ALAP = "https://onlinemunkaido.hu"
SOR_IDO = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")


@dataclass
class Esemeny:
    nev: str
    ido: datetime
    olvaso: str   # pl. "Épület", "Katona József u."
    irany: str    # "BE" vagy "KI"


def olvaso_bontasa(szoveg: str) -> tuple[str, str]:
    szoveg = " ".join(szoveg.split())
    m = re.match(r"^(.*?)\s+(BE|KI)$", szoveg, re.IGNORECASE)
    if m:
        return m.group(1).strip(), m.group(2).upper()
    return szoveg, ""


def sorok_feldolgozasa(sorok: list[list[str]], tz: ZoneInfo) -> list[Esemeny]:
    """A táblázat sorai: #, Név, Kártyaszám, Időpont, Olvasó. A kártyaszámot eldobjuk."""
    ki = []
    for s in sorok:
        cellak = [" ".join((c or "").split()) for c in s]
        ido_i = next((i for i, c in enumerate(cellak) if SOR_IDO.match(c)), None)
        if ido_i is None or ido_i < 2 or ido_i + 1 >= len(cellak):
            continue
        nev = cellak[1]
        olvaso, irany = olvaso_bontasa(cellak[ido_i + 1])
        if not nev or not irany:
            continue
        ido = datetime.strptime(cellak[ido_i], "%Y-%m-%d %H:%M").replace(tzinfo=tz)
        ki.append(Esemeny(nev, ido, olvaso, irany))
    return ki


def monitor_kiolvasasa(
    email: str,
    jelszo: str,
    most: datetime,
    vissza_ora: int = 26,
    max_lap: int = 15,
    alap: str = ALAP,
) -> list[Esemeny]:
    from playwright.sync_api import sync_playwright

    tz = most.tzinfo
    hatar = most - timedelta(hours=vissza_ora)
    esemenyek: list[Esemeny] = []

    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("OLM_BONGESZO") or None)
        ctx = b.new_context(locale="hu-HU", timezone_id="Europe/Budapest")
        pg = ctx.new_page()
        pg.set_default_timeout(30000)

        pg.goto(f"{alap}/login")
        pg.fill("input[placeholder='E-mail']", email)
        pg.fill("input[type='password']", jelszo)
        pg.click("button[type='submit']:has-text('bejelentkezés')")
        pg.wait_for_load_state("networkidle")
        if "/login" in pg.url:
            raise RuntimeError("Az OLM bejelentkezés nem sikerült (hibás e-mail vagy jelszó?).")

        pg.goto(f"{alap}/attendance/card-log")
        pg.wait_for_selector("table tbody tr td", timeout=45000)

        elozo_elso = None
        for _ in range(max_lap):
            pg.wait_for_function(
                "(e) => { const td = document.querySelector('table tbody tr td:nth-child(2)');"
                " return td && td.textContent.trim() !== '' && td.closest('tr').innerText !== e; }",
                arg=elozo_elso or "",
            )
            sorok = pg.eval_on_selector_all(
                "table tbody tr",
                "trs => trs.map(tr => [...tr.querySelectorAll('td')].map(td => td.innerText))",
            )
            elozo_elso = pg.eval_on_selector("table tbody tr", "tr => tr.innerText")
            uj = sorok_feldolgozasa(sorok, tz)
            esemenyek += uj
            if not uj or min(e.ido for e in uj) < hatar:
                break
            kov = pg.locator(".paginate_button.next:not(.disabled), a:has-text('Következő')").first
            if kov.count() == 0 or "disabled" in (kov.get_attribute("class") or ""):
                break
            kov.click()

        pg.goto(f"{alap}/logout")
        b.close()

    # azonos sorok kiszűrése (lapozás közben új belépés tolhatja el a sorokat)
    egyedi = {(e.nev, e.ido, e.olvaso, e.irany): e for e in esemenyek}
    return sorted((e for e in egyedi.values() if e.ido >= hatar), key=lambda e: e.ido)


def olm_kornyezetbol(most: datetime) -> list[Esemeny] | None:
    email, jelszo = os.environ.get("OLM_EMAIL"), os.environ.get("OLM_JELSZO")
    if not email or not jelszo:
        return None
    return monitor_kiolvasasa(email, jelszo, most, alap=os.environ.get("OLM_CIM", ALAP))
