# Dolgozati munkajegyzet – csomagszintű lexikális keresés

2026-11-08, `codex/case-package-search`; kiinduló main:
`8107c8104270cf276361b6c72c8c1fcc865fbd70`. Elkülönített, záróreview-val ellenőrzött fejlesztés.

Elkészült a kézzel összeállított ügycsomaghoz rendelt konkrét iratverziók
közös lexikális keresése, a meglévő normalizálás, módok és pontszámok újrahasználatával.
A közös döntetlenfeloldás dokumentált és determinisztikus. A források külön
iratként és fizikai szöveghelyként maradnak meg, azonos összeg vagy szöveg esetén is.

A keresés szerveroldali pillanatképet rögzít a csomag revíziójával, kézi
iratszerepekkel, tényleges kereshető hatókörrel és kimaradásokkal. Ez későbbi
csomagváltozás után is visszanyitható. A pontos szöveg és pozíció alapján
ellenőrzött forrásmegnyitás technikai eredetellenőrzés, nem szemantikai igazolás.

A felület elkülöníti az üres csomagot, a nulla találatot és a részleges vagy
teljesen sikertelen feldolgozhatóságot. Nem készít ezekből tartalmi hiányállítást.
Az iratszerep felhasználói metaadat, nem egy javaslat elfogadásának bizonyítéka.

A célzott regressziók, SQLite-/PostgreSQL-migrációs és zárolási ellenőrzés,
illetve az asztali/mobil böngészőpróba működési ellenőrzések. Nem történt
új relevancia-, pontosság- vagy modellminőségi mérés, embedding vagy generálás.
A szintetikus fixture-elvárások MI által készültek; emberi felülvizsgálatuk PENDING.

A záróreview nem talált reprodukált termékkódhibát. Három további felületi teszt
ellenőrzi, hogy csomagváltás után régi keresés, előzmény vagy forrásmegnyitás
válasza nem helyettesítheti az új eredményt. A végleges kódon 1177 teljes
backendteszt és 60 érintett frontendteszt sikeres, 0-s folyamatkilépéssel.
A tesztszámok műszaki ellenőrzést jelentenek, nem keresési pontosságot.

Ez **többiratos visszakeresés**, még nem csomagszintű RAG-válaszadás.
Az egy-dokumentumos evidence/RAG változatlan. Többiratos bizonyítékcsomaghoz
új, verziózott hatókör- és forrásszerződés, teljes bájt-/tokenkeret-ellenőrzés,
valamint külön modellválasz-értékelés szükséges. ACL és keresési teljesítményigazolás
sincs; a helyi demó nem többfelhasználós szolgáltatás.

Későbbi összehasonlításnál külön vizsgálható az egy- és többiratos forráslefedés,
a dokumentumonkénti hibás bevonás/kihagyás, a rangsor és a kézi forrásellenőrzés
ráfordítása. A mostani funkcionális tesztszám nem ezek becslése.

[Működés és indítás](case-package-search.md).

## Későbbi kiegészítés: determinisztikus kérdéstervezés

2026-11-08, `codex/question-package-search`, kiinduló main:
`90a0f90ef257957cdd6c7f1427af6d145de1f79d`. A fenti történeti eredmények
nem ennek az új változatnak a mérési eredményei.

Elkészült a teljes kérdésből indítható csomagkeresés. A
`case_question_lexical_plan_v1` előkészítő rögzített általános szavakat és
ismétléseket hagy el, az eredeti kérdést és tokenpozíciókat megőrzi. A felhasználó
megtekintheti és kézzel módosíthatja a keresőkifejezést, illetve választhatja a
korábbi kézi módot. A hosszú kérdés nem kap csendesen csonkolt keresést.
A terv, verzió és hash a meglévő keresési pillanatképbe kerül; régi eredmények
szerializált jelentése nem változik. A közös rangsor és konkrét verzióhatókör
ugyanaz marad. Modell vagy embedding nem vesz részt a kérdés előkészítésében.

Kilenc, a keresés előtt hash-sel rögzített szintetikus fejlesztési példa mutatta
a határt is: a pontos összeg- és határidőkérdés működik, de a ragozott alak
és a több szegmensben szétszórt keresőszavak ALL módban forrásokat hagynak ki.
Az explicit ANY mód visszahozza a két szükséges szegmenst, két többlettalálattal.
Ezek nem hangolásra használt utólagos elvárások: a kedvezőtlen eredmények is
megmaradtak. Az MI-előkészítésű elvárások emberi ellenőrzése PENDING.
Nincs általános keresési minőségre vagy természetesnyelv-megértésre bizonyíték.

46 közvetlen és 87 kapcsolódó backendteszt, 32 keresőfelületi teszt és a
statikus/build ellenőrzések technikai működést vizsgálnak, nem szemantikai
minőséget. Asztali és mobil böngészőpróba készült, élő generálás nélkül.
A Mockra korlátozott helyi bemutatóban az új böngészőmunkamenet is ugyanazt
a kérdést, tervet és forrást nyitja vissza.

Későbbi összehasonlításnál külön mérendő a kérdésből előállított kifejezés
használhatósága, a kézi pontosítás szükségessége, a forráslefedés és a
többlettalálatok relevanciája. Ez a kérdéstervező nem új szemantikus kereső,
nem csomagszintű válaszminőség-javítás és nem ACL-fejlesztés. A meglévő MI-prompt,
válaszséma és pénzügyi elfogadás változatlan.

### A kérdéskereső záróreview-jának eredménye

A v1 automatikus kifejezésképzése számalakokat veszteségesen írhatott át:
előjelet, elválasztót, százalék-/pénznemjelet vagy ismételt számrészt hagyott el.
Öt, javítás előtt hibázó regresszió igazolta ezt. A v2 az ilyen esetet nem
értelmezi újra, hanem kézi pontosítást kér és a teljes eredeti kérdést őrzi.
A korábbi v1-tervek ellenőrzése és változatlan visszanyitása megmaradt.
Ez óvatos technikai korlátozás, nem pénzügyi vagy szemantikai keresési javítás.

A köztes, 1274 tesztes teljes ellenőrzés után további Unicode-előjelváltozatok
igazolták a szűk jelvizsgálat hiányát; ennek javítása és hat regresszió indokolta
az új teljes futást. A köztes eredmény nem veszett el.
A végleges kódon egyszeri teljes backendfutás: 1280 sikeres teszt, tényleges
kilépés 0; 35 érintett frontendteszt sikeres. A statikus ellenőrzések, build,
valamint az indokolt asztali/mobil böngészőpróba is sikeres. Új modellhívás
vagy relevanciapontozás nem történt. A ragozás, a több szegmensre eső ALL cél
és az ANY többlettalálatok korlátja megmarad; a szintetikus elvárások emberi
ellenőrzése továbbra is PENDING.
