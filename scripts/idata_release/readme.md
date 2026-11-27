# iData release ellenőrző

Az `idata_release.py` a KiCad-projekt release előtti első ellenőrzési lépéseit végzi el.

## Release-mód és verziónév

Induláskor a script két lehetőséget kínál:

```text
Release mode: [1] Versioned release (default), [2] Project name:
```

Az **Enter vagy `1` a verziózott release-t választja**. A gyökérrajz
`title_block/rev` mezőjéből ajánl nevet: például az `Armfed` projekt és `3v17`
rev esetén `Armfed_3v17`. Terminálban ez előre kitöltött, szerkeszthető szöveg,
a kurzor a végén áll. Enterrel elfogadható. Hiányzó vagy üres rev esetén
`Armfed_` jelenik meg, amelyhez kötelező verziót írni. A projektnév és az
aláhúzás előtagját meg kell tartani; útvonalelválasztó és vezérlőkarakter nem
engedélyezett. Átirányított bemenetnél az üres sor fogadja el a javaslatot,
módosításhoz a teljes release-nevet kell megadni.

Verziózott módban csak az artifaktok kerülnek a munkaprojekt **melletti** mappába:

```text
Armfed/
├── Armfed/                  # KiCad munkaprojekt, változatlan néven
│   ├── Armfed.kicad_pro
│   ├── Armfed.kicad_sch
│   └── Armfed.kicad_pcb
└── Armfed_3v17/
    ├── DOC/                 # Armfed_3v17.pdf, Armfed_3v17_BOM.xls, stb.
    ├── PRODUCTION/          # Armfed_3v17_BOM.csv, Gerber ZIP, pozíciók
    └── Armfed_3v17.zip
```

Az ERC/DRC és az exportok az eredeti projektből dolgoznak. A projektfájlokat
nem másoljuk, nem nevezzük át, a rev mezőket nem írjuk át. A névjavaslat és az
eltérésvizsgálat csak a gyökérrajz rev mezőjét használja. Ha ettől eltérő
verziót adsz meg, a script figyelmeztet és `Continue? [y/N]` megerősítést kér.

Meglévő célmappa esetén a `DOC`, `PRODUCTION` és az adott release ZIP cseréjére
külön megerősítést kér; a mappa egyéb fájljait megőrzi. Csak explicit `y` vagy
`yes` engedi a folytatást. A generálás ideiglenes mappában történik, és csak az
összes export és a ZIP elkészülte után kerülnek az artifaktok a végleges helyre.
Exporthiba esetén a korábbi release megmarad. Telepítési hiba esetén a script
visszaállítja a korábbi kimeneteket; ha a visszaállítás is hibázik, kiírja a
megőrzött biztonsági másolat helyét. Más verziómappákat nem módosít.

A **`2` a korábbi működést választja**: a projekt saját mappájában keletkeznek a
projektnévvel elnevezett artifaktok, a korábbi kimenetek automatikus törlésével.
A Ctrl+C és a bemenet vége megszakítja a folyamatot.

## Használat

```bash
python3 idata_release.py /elérési/út/a/projektmappához
```

A megadott mappa nevének meg kell egyeznie a projekt gyökérfájljainak alapnevével. Például:

```text
Armfed_3v15/
├── Armfed_3v15.kicad_pro
├── Armfed_3v15.kicad_sch
├── Armfed_3v15.kicad_pcb
├── Controller.kicad_sch
├── GPS.kicad_sch
└── ...
```

A további `.kicad_sch` fájlok megengedettek, mert ezek hierarchikus schematic-lapok lehetnek. Az ERC a projekt nevét viselő gyökér-schematicon fut le.

## Folyamat

1. A script ellenőrzi a projektmappát, a projektfájlt, a gyökér-schematicot és a PCB-fájlt.
   Bekéri a release-módot, szükség esetén a verziónevet és a megerősítéseket.
   A további kimeneti útvonalak a kiválasztott release-mappára vonatkoznak;
   `<projekt>` helyén verziózott módban a release-név szerepel.
   A régi módban a korábbi kimenetek törlése már az ERC előtt megtörténik.
2. Lefuttatja a KiCad Electrical Rules Checkert (`kicad-cli sch erc`).
3. Lefuttatja a KiCad Design Rules Checkert (`kicad-cli pcb drc`).
4. Aktív warning vagy error esetén megkérdezi:

   ```text
   Continue? [y/N]
   ```

   Csak a `y` vagy `yes` válasz engedi a folytatást. Üres, ismeretlen vagy `n` válasz esetén a folyamat leáll.

   A KiCad által exclusionként jelölt eltéréseket külön kezeli. Ezeknél a kérdés:

   ```text
   Are excluded violations a problem? [Y/n]
   ```

   Az alapértelmezett válasz `yes`: üres vagy ismeretlen válasz esetén a folyamat leáll. Csak az explicit `n` vagy `no` válasz esetén számít az exclusion elfogadottnak és folytatódik a folyamat.

5. Ellenőrzi, hogy a projektben létezik-e az `IDATA_BOM_VIEW` BOM preset, és tartalmazza-e a következő látható mezőket:

   ```text
   Reference, Value, Footprint, PART NUMBER, Description, Qty
   ```

   A `Qty` mező KiCad-belső neve `${QUANTITY}` lehet. Hiányzó preset vagy mező esetén a script hibát ír ki, és a folyamat leáll.

6. Ha mindkét ellenőrzés sikeres, vagy a felhasználó minden problémánál engedélyezte a folytatást, és a BOM preset is érvényes, kiírja:

   ```text
   Starting release.
   ```

   A release indulása előtt ellenőrzi a `Board2Pdf`, a `Generate Interactive HTML BOM`, a Fabrication Toolkit és az `ssconvert` program/plugin meglétét. Ha az `ssconvert` hiányzik, a script hibával leáll, és jelzi, hogy a `gnumeric` csomagot kell telepíteni.

7. Verziózott módban ideiglenes kimeneti mappát készít elő; a régi release-hez ekkor még nem nyúl.
8. A kimeneti mappán belül létrehozza a `DOC/` és `PRODUCTION/` mappákat.
9. Elkészíti a teljes, hierarchikus schematic PDF plotot:

   ```text
   DOC/<projekt>.pdf
   ```

10. Elkészíti a projekt `IDATA_BOM_VIEW` presetjét használó CSV BOM-ot:

   ```text
   PRODUCTION/<projekt>_BOM.csv
   ```

   A DNP és `Exclude from BOM` jelölésű alkatrészek kimaradnak.

11. A CSV BOM-ból `ssconvert` segítségével elkészíti a régi Excel `.xls` formátumú BOM-ot:

   ```text
   DOC/<projekt>_BOM.xls
   ```

   A konverzió a `Gnumeric_Excel:excel_biff8` exporterrel történik. Sikertelen konverzió esetén a release hibával leáll.

12. Meghívja a Board2Pdf plugint, és elkészíti a PCB Assembly PDF-et:

   ```text
   DOC/<projekt>_Assembly.pdf
   ```

   A script először a `board2pdf` parancsot keresi a `PATH`-ban, majd a KiCad 9 felhasználói pluginját. Ha a plugin nem található, a release hibával leáll, és jelzi, hogy a Board2Pdf plugint telepíteni kell.

13. Meghívja a `Generate Interactive HTML BOM` plugint, böngésző megnyitása nélkül, és elkészíti az interaktív HTML BOM-ot:

   ```text
   DOC/<projekt>.html
   ```

   A plugin futtatásakor a script rögzíti a `--no-browser`, az abszolút kimeneti `DOC` útvonalat használó `--dest-dir` és `--name-format <projekt>` opciókat. Ha a plugin nem található, a release még a `Starting release.` üzenet előtt hibával leáll. A plugin telepített példányát a KiCad felhasználói pluginmappáiban keresi.

14. Meghívja a Fabrication Toolkit plugint a PCB gyártási fájljainak elkészítéséhez. A script a plugin GUI-alapértékeit követő automatikus fordítást és zónafeltöltést használja, nem készít plugin-backupot, és nem nyit meg böngészőt.

   A plugin alapértelmezett `production/` kimenetéből a következő fájlok kerülnek a nagybetűs `PRODUCTION/` mappába:

   ```text
   production/<projekt>.zip       → PRODUCTION/<projekt>_Gerber.zip
   production/positions.csv       → PRODUCTION/<projekt>_Positions.csv
   ```

   Elsődlegesen a projekt nevű ZIP-et keresi. Ha a plugin a PCB title/revision beállítása miatt más nevet ad, akkor csak egyetlen friss ZIP esetén használja azt forrásként. A másolások és a célfájlok ellenőrzése után a kisbetűs `production/` mappa törlődik. Hiányzó Fabrication Toolkit plugin, hiányzó kimeneti fájl vagy sikertelen másolás esetén a release hibával leáll, és a `production/` mappát megőrzi a hiba kivizsgálásához.

15. Ha minden korábbi lépés sikeres, a `DOC/` és `PRODUCTION/` mappák tartalmából elkészíti a kimeneti mappa gyökerébe kerülő release-archívumot:

   ```text
   <projekt>.zip
   ```

   Az archívum a `DOC/` és `PRODUCTION/` mappákat is tartalmazza.

16. Verziózott módban a kész artifaktokat a végleges release-mappába telepíti.

Az ERC- és DRC-riportok JSON formátumban, ideiglenes fájlba készülnek, majd feldolgozás után törlődnek. Az aktív és excluded eltérések külön összesítésben jelennek meg a terminálon.

A korábbi kimenetek kérdés nélküli törlése csak a `2` (projektnév) módra vonatkozik.

## Kilépési kódok

- `0`: az ellenőrzések, a schematic PDF, a CSV és XLS BOM, a Board2Pdf Assembly PDF, az interaktív HTML BOM, a Fabrication Toolkit kimenetei és a release-archívum generálása is sikeres.
- `1`: felhasználói megszakítás, bemenetvége vagy elutasított megerősítés.
- `2`: hibás projektútvonal, hiányzó vagy nem egyértelmű projektfájl, hibás BOM preset, illetve KiCad CLI-, riport- vagy artifact-generálási hiba.

## Fejlesztői ellenőrzés

```bash
python3 -m unittest discover -v -s scripts/idata_release -p 'test_*.py'
```

A tesztparancsot a repository gyökeréből kell futtatni. Az exportáló külső
programokat a tesztek helyettesítik; a terminálos névszerkesztést pszeudoterminál
ellenőrzi.

## Jelenlegi hatókör

Ez a verzió az ERC/DRC ellenőrzést, a schematic PDF plotot, a CSV és XLS BOM, a Board2Pdf Assembly PDF, az interaktív HTML BOM, a Fabrication Toolkit gyártási kimeneteinek és a teljes release-archívum generálását végzi el. A további release-lépéseket később adjuk hozzá.
