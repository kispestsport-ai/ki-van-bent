"""Beosztás kiolvasása, műszaklista készítése és titkosítása a weboldal számára.

Használat:
  python -m feldolgozo.fut                      # éles: Google tábla, kimenet: docs/adat.enc
  python -m feldolgozo.fut --minta tests/minta --most 2026-12-20T11:00 --nyers /tmp/adat.json

Környezeti változók (GitHub titkok):
  GOOGLE_SERVICE_ACCOUNT   a service account JSON kulcsa
  BEALLITASOK_TITKOS       {"tablak": {"2026": "<tábla azonosító>", ...}, "irodai": [...]}
  OLDAL_JELSZO             a weboldal jelszava
  OLM_EMAIL, OLM_JELSZO    OLM belépés a Monitor (kártyás jelenlét) kiolvasásához; ha hiányzik, csak a beosztás látszik
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .beosztas import (
    feldolgoz,
    havi_lap_beolvasasa,
    irodai_muszakok,
    szabadsag_lap_beolvasasa,
    tiszta_nev,
)
from .forras import forras_kornyezetbol
from .olm import Esemeny, olm_kornyezetbol

GYOKER = Path(__file__).resolve().parent.parent


def honapok(kezd: date, veg: date):
    ev, ho = kezd.year, kezd.month
    while (ev, ho) <= (veg.year, veg.month):
        yield ev, ho
        ho += 1
        if ho == 13:
            ev, ho = ev + 1, 1


def titkosit(adat: bytes, jelszo: str, so: str, iteracio: int) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    kulcs = hashlib.pbkdf2_hmac("sha256", jelszo.encode("utf-8"), so.encode("utf-8"), iteracio, 32)
    iv = secrets.token_bytes(12)
    rejtett = AESGCM(kulcs).encrypt(iv, adat, None)
    return {
        "v": 1,
        "so": so,
        "iteracio": iteracio,
        "iv": base64.b64encode(iv).decode(),
        "adat": base64.b64encode(rejtett).decode(),
    }


def keszit(forras, beall: dict, titkos: dict, most: datetime) -> dict:
    tz = ZoneInfo(beall["idozona"])
    ma = most.date()
    kezd, veg = ma - timedelta(days=1), ma + timedelta(days=beall["elore_napok"])
    napok = [kezd + timedelta(days=i) for i in range((veg - kezd).days + 1)]

    blokk_info = {b["kulcs"]: b for b in beall["blokkok"]}
    irodai = titkos.get("irodai", [])
    irodai_nevek = {f["nev"] for f in irodai}
    for f in irodai:
        f["blokk"] = "iroda:" + f["nev"]
        blokk_info[f["blokk"]] = {"telephely": f.get("telephely", "Uszoda"), "reszleg": f.get("reszleg", "Iroda")}

    bejegyzesek, megjegyzesek = [], []
    szabadsag: dict[str, set[date]] = {}
    forrasok = []
    for ev, ho in honapok(kezd, veg):
        tabla = titkos["tablak"].get(str(ev))
        if not tabla:
            megjegyzesek.append(f"{ev}. évre nincs beállított tábla.")
            continue
        lapnev = beall["havi_lapok"][ho - 1]
        sorok = forras.lap(tabla, lapnev, "A1:AH250")
        if sorok is None:
            megjegyzesek.append(f"Nincs {lapnev} lap a {ev}. évi táblában.")
        else:
            bejegyzesek += havi_lap_beolvasasa(sorok, ev, ho, beall)
            forrasok.append(f"{ev}. {lapnev.lower()}")
        szlap = forras.lap(tabla, beall["szabadsag_lapok"][ho - 1], "A1:G120")
        if szlap:
            for nev, nap_szamok in szabadsag_lap_beolvasasa(szlap).items():
                for n in nap_szamok:
                    try:
                        szabadsag.setdefault(nev, set()).add(date(ev, ho, n))
                    except ValueError:
                        pass

    alias = {tiszta_nev(k): v for k, v in titkos.get("nevek", {}).items() if not k.startswith("_")}
    for b in bejegyzesek:
        b.nev = alias.get(b.nev, b.nev)
    szabadsag = {alias.get(n, n): d for n, d in szabadsag.items()}

    rejtett = set(titkos.get("rejtett", []))
    bejegyzesek = [b for b in bejegyzesek if b.nev not in rejtett]
    szabadsag = {n: d for n, d in szabadsag.items() if n not in rejtett}
    irodai = [f for f in irodai if f["nev"] not in rejtett]
    irodai_nevek = {f["nev"] for f in irodai}

    e = feldolgoz(bejegyzesek, beall)
    if e.ismeretlen:
        megjegyzesek.append("Ismeretlen kód a beosztásban: " + ", ".join(sorted(e.ismeretlen)) + ".")

    # irodai dolgozók: a beosztás SZ kódja és a szabadságlap együtt számít
    tavol_napok: dict[str, set[date]] = {n: set(d) for n, d in szabadsag.items() if n in irodai_nevek}
    for nev, _b, nap, _t in e.tavollet:
        tavol_napok.setdefault(nev, set()).add(nap)
    van_muszakja: dict[str, set[date]] = {}
    for m in e.muszakok:
        van_muszakja.setdefault(m.nev, set()).add(m.kezd.date())
    muszakok = e.muszakok + irodai_muszakok(irodai, napok, tavol_napok, van_muszakja, beall)

    tavollet = list(e.tavollet)
    for f in irodai:
        jelolt = {(n, d) for n, _b, d, _t in e.tavollet}
        for d in sorted(szabadsag.get(f["nev"], set())):
            if (f["nev"], d) not in jelolt:
                tavollet.append((f["nev"], f["blokk"], d, "szabadság"))

    # az irodai dolgozó távolléte a saját részlegénél jelenjen meg; a beosztott műszakja
    # viszont a beosztás blokkjánál marad (pl. egy csoportvezető beosztott gépész nappalja)
    def hova(nev: str, blokk: str) -> str:
        return "iroda:" + nev if nev in irodai_nevek else blokk

    nevek = sorted({m.nev for m in muszakok} | {t[0] for t in tavollet} | irodai_nevek)
    idx = {n: i for i, n in enumerate(nevek)}
    hasznalt_blokkok: dict[str, int] = {}

    def b_idx(kulcs: str) -> int:
        if kulcs not in hasznalt_blokkok:
            hasznalt_blokkok[kulcs] = len(hasznalt_blokkok)
        return hasznalt_blokkok[kulcs]

    ablak_kezd = datetime.combine(kezd, datetime.min.time(), tz)
    ablak_veg = datetime.combine(veg + timedelta(days=1), datetime.min.time(), tz)
    ki_muszak = [
        {
            "n": idx[m.nev],
            "b": b_idx(m.blokk),
            "k": m.kezd.isoformat(),
            "v": m.veg.isoformat(),
            "c": m.cimke,
        }
        for m in sorted(muszakok, key=lambda x: (x.kezd, x.nev))
        if m.veg > ablak_kezd and m.kezd < ablak_veg
    ]
    ki_tavol = [
        {"n": idx[n], "b": b_idx(hova(n, b)), "d": d.isoformat(), "t": t}
        for n, b, d, t in sorted(tavollet, key=lambda x: (x[2], x[0]))
        if kezd <= d <= veg
    ]
    for b in beall["blokkok"]:
        b_idx(b["kulcs"])  # minden részleg látszódjon, akkor is, ha épp üres
    otthon = {idx[f["nev"]]: b_idx(f["blokk"]) for f in irodai}

    blokkok = [None] * len(hasznalt_blokkok)
    for kulcs, i in hasznalt_blokkok.items():
        info = blokk_info.get(kulcs, {"telephely": "Egyéb", "reszleg": kulcs})
        blokkok[i] = {
            "telephely": info["telephely"],
            "reszleg": info["reszleg"],
            "kell": kulcs in beall.get("mindig_kell", []),
            "iroda": kulcs.startswith("iroda:"),
        }

    tel = titkos.get("telefonok", {})
    return {
        "telefon": {
            "reszleg": {k: v for k, v in tel.get("reszleg", {}).items() if not k.startswith("_")},
            "szemely": {k: v for k, v in tel.get("szemely", {}).items() if not k.startswith("_")},
        },
        "irodai_munkaido": beall["irodai_munkaido"],
        "otthon": otthon,
        "frissitve": most.isoformat(timespec="minutes"),
        "forras": forrasok,
        "nevek": nevek,
        "blokkok": blokkok,
        "muszakok": ki_muszak,
        "tavol": ki_tavol,
        "megjegyzesek": megjegyzesek,
    }


def kartya_hozzaadasa(adat: dict, esemenyek: list[Esemeny] | None, beall: dict, titkos: dict, most: datetime):
    if esemenyek is None:
        adat["kartya"] = None
        return
    alias = {tiszta_nev(k): v for k, v in titkos.get("nevek", {}).items() if not k.startswith("_")}
    olvasok = beall["olm"]["olvasok"]
    nevek = adat["nevek"]
    idx = {n: i for i, n in enumerate(nevek)}
    ki = []
    rejtett = set(titkos.get("rejtett", []))
    for e in sorted(esemenyek, key=lambda x: x.ido):
        nev = tiszta_nev(e.nev)
        nev = alias.get(nev, nev)
        if nev in rejtett:
            continue
        if nev not in idx:
            idx[nev] = len(nevek)
            nevek.append(nev)
        ki.append({"n": idx[nev], "i": e.ido.isoformat(), "r": e.irany, "t": olvasok.get(e.olvaso, "Egyéb")})
    adat["kartya"] = {
        "lekerdezve": most.isoformat(timespec="minutes"),
        "friss_perc": beall["olm"]["friss_perc"],
        "keses_perc": beall["olm"]["keses_perc"],
        "esemenyek": ki,
    }


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--minta", help="mintamappa táblák helyett (teszt)")
    p.add_argument("--titkos", help="BEALLITASOK_TITKOS fájlból (teszt)")
    p.add_argument("--most", help="időpont, pl. 2027-01-12T14:00 (teszt)")
    p.add_argument("--nyers", help="a titkosítatlan JSON ide is kiíródik (csak helyi teszthez)")
    p.add_argument("--olm-minta", help="OLM események JSON fájlból (teszt)")
    p.add_argument("--kimenet", default=str(GYOKER / "docs" / "adat.enc"))
    a = p.parse_args(argv)

    beall = json.loads((GYOKER / "beallitasok.json").read_text(encoding="utf-8"))
    tz = ZoneInfo(beall["idozona"])
    titkos_szoveg = Path(a.titkos).read_text(encoding="utf-8") if a.titkos else os.environ.get("BEALLITASOK_TITKOS")
    if not titkos_szoveg:
        raise SystemExit("Hiányzik a BEALLITASOK_TITKOS (táblák és irodai dolgozók).")
    titkos = json.loads(titkos_szoveg)
    most = datetime.fromisoformat(a.most).replace(tzinfo=tz) if a.most else datetime.now(tz)

    adat = keszit(forras_kornyezetbol(a.minta), beall, titkos, most)
    esemenyek = None
    if a.olm_minta:
        from .olm import sorok_feldolgozasa
        esemenyek = sorok_feldolgozasa(json.loads(Path(a.olm_minta).read_text(encoding="utf-8")), tz)
    else:
        try:
            esemenyek = olm_kornyezetbol(most)
        except Exception as hiba:  # az oldal a beosztással akkor is működjön
            adat["megjegyzesek"].append(f"Az OLM Monitor most nem volt elérhető ({type(hiba).__name__}).")
            print("OLM hiba:", hiba, file=sys.stderr)
    kartya_hozzaadasa(adat, esemenyek, beall, titkos, most)

    nyers = json.dumps(adat, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if a.nyers:
        Path(a.nyers).write_bytes(nyers)

    jelszo = os.environ.get("OLDAL_JELSZO")
    if not jelszo:
        raise SystemExit("Hiányzik az OLDAL_JELSZO.")
    if len(jelszo) < 16:
        print("Figyelem: a jelszó 16 karakternél rövidebb.", file=sys.stderr)
    Path(a.kimenet).parent.mkdir(parents=True, exist_ok=True)
    Path(a.kimenet).write_text(json.dumps(titkosit(nyers, jelszo, beall["so"], beall["iteracio"])), encoding="utf-8")
    if adat.get("kartya"):
        print(f"OLM: {len(adat['kartya']['esemenyek'])} kártyaesemény.")
    print(f"Kész: {len(adat['muszakok'])} műszak, {len(adat['tavol'])} távollét, {len(adat['nevek'])} név.")
    for m in adat["megjegyzesek"]:
        print("Megjegyzés:", m)


if __name__ == "__main__":
    main()
