# Ki van bent

Belső oldal a Kispesti Uszoda és Sportközpont vezetésének: ki dolgozik most az Uszodában, a Tichyben és Káptalanfüreden. A beosztás a Google Drive-on vezetett „Beosztás, szabadságok” táblákból, a tényleges belépések az OLM Monitorból jönnek.

## Hogyan működik

1. A GitHub tízpercenként lefuttatja a `feldolgozo` programot.
2. A program kiolvassa a havi beosztást (JANUÁR ... DECEMBER lapok) és a szabadságlapot (JAN ... DEC), és elkészíti a tegnaptól számított 35 nap műszaklistáját.
3. Ha meg van adva OLM belépés, háttérböngészővel bejelentkezik az OLM-be, kiolvassa a Jelenlétek, Monitor oldalról az elmúlt 26 óra kártyás be- és kilépéseit, majd kijelentkezik. Az OLM-ben semmit nem módosít, a kártyaszámot nem viszi át.
4. Az egészet jelszóval titkosítja (AES-256-GCM, PBKDF2 kulcsképzés), és a `docs/adat.enc` fájlba írja. Nyílt adat nem kerül fel a GitHubra.
5. Az oldal a böngészőben fejti vissza az adatot, és percre pontosan kiszámolja, ki van bent.
6. A „Jegyezze meg ez az eszköz” beállításnál a böngésző a jelszóból képzett kulcsot tárolja, magát a jelszót nem. Jelszócsere után mindenhol újra be kell lépni.

## Telepítés (egyszer kell)

### 1. Google service account

1. Nyisd meg a https://console.cloud.google.com oldalt az intézményi Google fiókkal, és hozz létre egy projektet (például „kidolgozik”).
2. APIs & Services, Library: kapcsold be a **Google Sheets API**-t.
3. IAM & Admin, Service Accounts: hozz létre egy service accountot (szerepkör nem kell).
4. A service account Keys fülén: Add key, Create new key, JSON. A letöltött fájlt őrizd meg, de ne tedd a repóba.
5. A két táblát (Beosztás, szabadságok 2026 és 2027) oszd meg a service account e-mail címével, **Megtekintő** joggal. A címet a JSON fájl `client_email` sora tartalmazza.

### 2. GitHub repó

1. A repó nyilvános, mert ingyenes fiókkal a GitHub Pages csak így működik. Ez nem baj: a repóban nincs név, táblaazonosító és jelszó, a beosztás csak titkosítva kerül fel. A `titkos_beallitasok.json` fájlt soha ne töltsd fel ide.
2. Amíg a titkok nincsenek beállítva, az ütemezett futás kihagyja a frissítést (az Actions fülön egy megjegyzés jelzi).
3. Settings, Secrets and variables, Actions, New repository secret. Ezek a titkok kellenek:

| Név | Tartalom |
|---|---|
| `GOOGLE_SERVICE_ACCOUNT` | a letöltött JSON kulcs teljes tartalma |
| `BEALLITASOK_TITKOS` | a `titkos_beallitasok.json` teljes tartalma |
| `OLDAL_JELSZO` | az oldal jelszava; minél hosszabb, annál jobb, mert a titkosított fájl nyilvánosan letölthető |
| `OLM_EMAIL` | az OLM felhasználó e-mail címe (elhagyható, ekkor csak a beosztás látszik) |
| `OLM_JELSZO` | az OLM felhasználó jelszava |

4. Settings, Pages, Build and deployment: a Source legyen **GitHub Actions**.
5. Actions fül, „Beosztás frissítése”, Run workflow. Néhány perc múlva az oldal elérhető: `https://<felhasználónév>.github.io/<repó neve>/`

## Amit az oldal az OLM adatból mutat

- A beosztott dolgozó neve mellett: „belépett 06:57”, ha a kártyája szerint bent van.
- „nem lépett be”, ha a műszakja több mint 20 perce elkezdődött, és nincs belépése. Irodai munkaidőnél ezt nem jelzi.
- „Bent van, de nincs beosztva”: akinek a kártyája szerint bent van, de a beosztás szerint egy órán belül nincs műszakja.
- Ha a kártyaadat 45 percnél régebbi, vagy másik időpontot nézel, csak a beosztás látszik.
- Az olvasók telephelyhez rendelése a `beallitasok.json` `olm` részében van („Épület”: Uszoda, „Katona József u.”: Tichy).

## Karbantartás

- **Új év:** a `BEALLITASOK_TITKOS` titokban a `tablak` részhez add hozzá az új tábla azonosítóját (a tábla címében a `/d/` utáni rész), és oszd meg a táblát a service accounttal.
- **Új irodai dolgozó, részleg:** a `BEALLITASOK_TITKOS` `irodai` listája. Az irodai dolgozó munkanapokon irodai időben bent van, kivéve ha szabadságon van, vagy a beosztásban aznapra külön műszakja van.
- **Névváltozatok:** ha a táblákban ugyanaz a dolgozó más néven szerepel (becenév és hivatalos név), a `nevek` részben kell egyesíteni.
- **Műszakok időpontja:** a `beallitasok.json` `kodok` része. A `kezd` a műszak kezdete, a `vege` a vége. A hosszt a tábla óraszám sora adja. Ha a táblában idősáv szerepel (például `6-14`), az a mérvadó.
- **Ünnepnapok:** a `beallitasok.json` `unnepnapok` és `athelyezett_munkanapok` listája.
- **Jelszócsere:** az `OLDAL_JELSZO` titok átírása, utána Run workflow.
- **Ha valami hibás:** az oldal alján megjelennek a program megjegyzései (például ismeretlen kód vagy hiányzó lap). A futás részletei az Actions fülön láthatók.

## Helyi próba

```
pip install -r requirements.txt
set GOOGLE_SERVICE_ACCOUNT=<a JSON tartalma>
set OLDAL_JELSZO=<jelszó>
python -m feldolgozo.fut --titkos titkos_beallitasok.json --nyers proba.json
```

A `proba.json` titkosítatlan, a vizsgálat után töröld.

## Korlátok

- A beosztás forrása a Drive-on lévő tábla. Ha egy cserét nem vezetnek át a táblába, a terv eltér, ezt a kártyaadat mutatja meg.
- Az OLM kiolvasása a weboldal felületét használja. Ha az OLM átalakítja a Monitor oldalt, a kiolvasás leállhat; ilyenkor az oldal alján megjelenik, hogy az OLM nem volt elérhető, a beosztás továbbra is látszik.
- Első körben az igazgató OLM fiókjával fut. Ha elkészül egy csak olvasási jogú OLM felhasználó, elég az `OLM_EMAIL` és `OLM_JELSZO` titkot átírni.
- A GitHub ütemezett futása terhelés idején késhet néhány percet.
- Az oldal a böngésző óráját használja, magyar időzónára beállított gépen pontos.
