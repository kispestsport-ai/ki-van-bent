"""A Google táblában vezetett havi beosztás beolvasása és műszakokká alakítása.

A havi lap (JANUÁR ... DECEMBER) részlegenként blokkokból áll. Minden blokk
fejléce a részleg neve, alatta (vagy ugyanabban a sorban) a napok száma,
majd dolgozónként két sor: a kódok sora és az óraszámok sora.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IDOSAV = re.compile(r"^\s*(\d{1,2})(?:[:.](\d{2}))?\s*-\s*(\d{1,2})(?:[:.](\d{2}))?\s*$")


@dataclass
class Bejegyzes:
    nev: str
    blokk: str
    nap: date
    kod: str
    ora: float | None


@dataclass
class Muszak:
    nev: str
    blokk: str
    kezd: datetime
    veg: datetime
    kod: str
    cimke: str


@dataclass
class Eredmeny:
    muszakok: list[Muszak] = field(default_factory=list)
    tavollet: list[tuple[str, str, date, str]] = field(default_factory=list)  # nev, blokk, nap, tipus
    ismeretlen: set[str] = field(default_factory=set)
    nevek_blokkja: dict[str, list[str]] = field(default_factory=dict)


def tiszta_nev(nev: str) -> str:
    nev = re.sub(r"\(\d+\)", "", nev or "")
    return re.sub(r"\s+", " ", nev).strip()


def ora_szam(ertek: str) -> float | None:
    ertek = (ertek or "").strip().replace(",", ".")
    if not ertek:
        return None
    try:
        return float(ertek)
    except ValueError:
        return None


def _cella(sor: list[str], i: int) -> str:
    return sor[i].strip() if i < len(sor) and sor[i] is not None else ""


def _naposzlopok(sor: list[str]) -> dict[int, int] | None:
    """Ha a sor B oszloptól 1, 2, 3 ... számokat tartalmaz, visszaadja az oszlop -> nap párokat."""
    if _cella(sor, 1) != "1" or _cella(sor, 2) != "2":
        return None
    oszlopok = {}
    for i in range(1, len(sor)):
        c = _cella(sor, i)
        if c.isdigit() and 1 <= int(c) <= 31 and int(c) == len(oszlopok) + 1:
            oszlopok[i] = int(c)
        elif oszlopok:
            break
    return oszlopok if len(oszlopok) >= 28 else None


def blokk_kulcs(cim: str, beall: dict) -> str | None:
    for b in beall["blokkok"]:
        if re.search(b["minta"], cim.strip(), re.IGNORECASE):
            return b["kulcs"]
    return None


def havi_lap_beolvasasa(sorok: list[list[str]], ev: int, ho: int, beall: dict) -> list[Bejegyzes]:
    bejegyzesek: list[Bejegyzes] = []
    blokk = None
    napok: dict[int, int] | None = None
    i = 0
    while i < len(sorok):
        sor = sorok[i] or []
        elso = _cella(sor, 0)
        ures = not any(_cella(sor, j) for j in range(len(sor)))

        if ures:
            blokk, napok = None, None
            i += 1
            continue

        kulcs = blokk_kulcs(elso, beall) if elso else None
        if kulcs:
            blokk = kulcs
            napok = _naposzlopok(sor)
            if napok is None and i + 1 < len(sorok):
                napok = _naposzlopok(sorok[i + 1] or [])
                i += 1
            i += 1
            # a napnevek sora (K, SZ, CS ...) az első oszlopban üres
            if i < len(sorok) and not _cella(sorok[i] or [], 0) and _naposzlopok(sorok[i] or []) is None:
                i += 1
            continue

        if blokk and napok and elso:
            nev = tiszta_nev(elso)
            kov = sorok[i + 1] if i + 1 < len(sorok) else []
            ora_sor = kov if kov and not _cella(kov, 0) else []
            for osz, nap in napok.items():
                kod = _cella(sor, osz)
                if not kod:
                    continue
                try:
                    d = date(ev, ho, nap)
                except ValueError:
                    continue
                bejegyzesek.append(Bejegyzes(nev, blokk, d, kod.upper(), ora_szam(_cella(ora_sor, osz))))
            i += 2 if ora_sor else 1
            continue
        i += 1
    return bejegyzesek


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def kod_szabaly(kod: str, blokk: str, beall: dict) -> dict | None:
    kodok = beall["kodok"]
    return kodok.get("blokk", {}).get(blokk, {}).get(kod) or kodok["altalanos"].get(kod)


def muszak_ido(b: Bejegyzes, beall: dict, tz: ZoneInfo) -> tuple[datetime, datetime, str] | None:
    m = IDOSAV.match(b.kod)
    if m:
        h1, m1, h2, m2 = m.groups()
        kezd = datetime.combine(b.nap, time(int(h1) % 24, int(m1 or 0)), tz)
        veg = datetime.combine(b.nap, time(int(h2) % 24, int(m2 or 0)), tz)
        if veg <= kezd:
            veg += timedelta(days=1)
        return kezd, veg, f"{int(h1)}:{(m1 or '00')}-{int(h2)}:{(m2 or '00')}"
    sz = kod_szabaly(b.kod, b.blokk, beall)
    if not sz:
        return None
    hossz = b.ora if b.ora and b.ora > 0 else sz.get("hossz", 8)
    if "kezd_hosszu" in sz and hossz >= 10:
        kezd = datetime.combine(b.nap, _hhmm(sz["kezd_hosszu"]), tz)
        veg = kezd + timedelta(hours=hossz)
    elif "kezd" in sz:
        kezd = datetime.combine(b.nap, _hhmm(sz["kezd"]), tz)
        veg = kezd + timedelta(hours=hossz)
    else:
        veg = datetime.combine(b.nap, _hhmm(sz["vege"]), tz)
        kezd = veg - timedelta(hours=hossz)
    return kezd, veg, sz.get("cimke", b.kod)


def _otthoni_blokk(kod: str, beall: dict) -> str | None:
    for elotag, blokk in sorted(beall["kod_blokk"].items(), key=lambda x: -len(x[0])):
        if elotag.startswith("_"):
            continue
        if kod.startswith(elotag) and kod in beall["kodok"]["altalanos"]:
            return blokk
    return None


def feldolgoz(bejegyzesek: list[Bejegyzes], beall: dict) -> Eredmeny:
    tz = ZoneInfo(beall["idozona"])
    e = Eredmeny()
    szab = {k.upper() for k in beall["szabadsag_kodok"]}
    tavol = {k.upper() for k in beall["tavol_kodok"]}
    ures = {k.upper() for k in beall["ures_kodok"]}

    # ugyanaz a dolgozó, ugyanaz a nap, ugyanaz a kód több blokkban: csak egyszer
    csoport: dict[tuple[str, date, str], list[Bejegyzes]] = {}
    for b in bejegyzesek:
        e.nevek_blokkja.setdefault(b.nev, [])
        if b.blokk not in e.nevek_blokkja[b.nev]:
            e.nevek_blokkja[b.nev].append(b.blokk)
        csoport.setdefault((b.nev, b.nap, b.kod), []).append(b)

    for (nev, nap, kod), lista in csoport.items():
        b = lista[0]
        if len(lista) > 1:
            otthon = _otthoni_blokk(kod, beall)
            b = next((x for x in lista if x.blokk == otthon), lista[0])
        if kod in ures:
            continue
        if kod in szab or kod in tavol:
            e.tavollet.append((nev, b.blokk, nap, "szabadság" if kod in szab else "távol"))
            continue
        ido = muszak_ido(b, beall, tz)
        if ido is None:
            e.ismeretlen.add(kod)
            continue
        kezd, veg, cimke = ido
        e.muszakok.append(Muszak(nev, b.blokk, kezd, veg, kod, cimke))
    return e


SZAMOK = re.compile(r"(\d{1,2})\s*\.?\s*(?:-\s*(\d{1,2}))?")


def szabadsag_napok(szoveg: str) -> set[int]:
    """'7., 16-18., 23.,28-31.' -> {7, 16, 17, 18, 23, 28, 29, 30, 31}"""
    napok: set[int] = set()
    for a, b in SZAMOK.findall(szoveg or ""):
        a = int(a)
        b = int(b) if b else a
        if 1 <= a <= 31 and a <= b <= 31:
            napok.update(range(a, b + 1))
    return napok


def szabadsag_lap_beolvasasa(sorok: list[list[str]]) -> dict[str, set[int]]:
    """A rövid nevű lap (JAN, FEB ...) 'Kérelem alapján' oszlopa: név -> szabadságnapok."""
    eredmeny: dict[str, set[int]] = {}
    for sor in sorok:
        nev = tiszta_nev(_cella(sor, 1))
        if not nev or nev.lower() in ("név", "nev"):
            continue
        napok = szabadsag_napok(_cella(sor, 2))
        if napok:
            eredmeny[nev] = napok
    return eredmeny


def munkanap(d: date, beall: dict) -> bool:
    iso = d.isoformat()
    if iso in beall.get("athelyezett_munkanapok", []):
        return True
    if iso in beall.get("unnepnapok", []):
        return False
    return d.weekday() < 5


def irodai_muszakok(
    irodai: list[dict],
    napok: list[date],
    tavollet_napok: dict[str, set[date]],
    van_muszakja: dict[str, set[date]],
    beall: dict,
) -> list[Muszak]:
    """Irodai munkarendű dolgozók: munkanapon irodai időben bent vannak, ha nincs szabadságon,
    és aznapra nincs külön műszakjuk a beosztásban."""
    tz = ZoneInfo(beall["idozona"])
    mi = beall["irodai_munkaido"]
    ki = []
    for d in napok:
        if not munkanap(d, beall):
            continue
        ido = mi["pentek"] if d.weekday() == 4 else mi["het"]
        for f in irodai:
            if f.get("munkarend") == "csak_kartya":
                continue
            nev = f["nev"]
            if d in tavollet_napok.get(nev, set()) or d in van_muszakja.get(nev, set()):
                continue
            ido_f = f.get("munkaido", ido)
            kezd = datetime.combine(d, _hhmm(ido_f["kezd"]), tz)
            veg = datetime.combine(d, _hhmm(ido_f["vege"]), tz)
            ki.append(Muszak(nev, f.get("blokk", "iroda"), kezd, veg, "IRODA", "irodai munkaidő"))
    return ki
