# Dolgozati Munkajegyzet: Mentett CLI-elemzés Webes Megtekintése

2026-11-12. Az egyszeri szintetikus OpenAI-elemzőpróba eddig csak saját JSON-
bizonyítékából volt visszanyitható. A CLI-folytatás azonosítója nem azonos az
eredeti keresésével, ezért a normál HTTP-előzmény szigorú kötése ezt nem fogadta
el. A megoldás nem e szabály lazítása, hanem a meglévő alkalmazás elkülönített,
csak olvasható nézete, az eredeti folytatási kapcsolat teljes ellenőrzésével.

A megőrzött válasz és forrásai új, izolált szintetikus demótárból jelennek meg,
eredeti azonosítókkal és hash-ekkel. A nyers válasz sémáját a meglévő adapter
csak feldolgozza; nem küldi újra. Az állításokat a közös elfogadó függvény veti
össze a nyers adatokkal. A csomag és az idézetek a meglévő csomagépítővel,
csak olvasható adatbázissnapshot ellenében ellenőrzöttek. A forrás a saját
dokumentumhoz, konkrét verzióhoz, oldalhoz és karaktertartományhoz kötött.

A külön API kizárólag GET-et fogad. A demóindító a meglévő alkalmazást használja,
de minden író kérést és kimenő szolgáltatói kapcsolatot tilt. Megnyitás és
frissítés nem jelent új mérést, modellhívást, engedélyt vagy költségfoglalást.
Az eredeti bizonyíték, adatbázis, költségnapló és emberi minősítés változatlan.

Az asztali és mobil böngészőpróba a korábban létrejött két állítás és négy saját
idézet megjelenítését, forrásmegnyitását és újratöltését igazolta. A programtesztek
idegen vagy módosított bizonyíték elutasítását és az eredeti adatok megőrzését
ellenőrzik. Ezek műszaki integrációs eredmények, nem új tartalmi értékelések vagy
általános RAG-/modellminőség-igazolások.

Az eredeti elemzőpróba és a külön végrehajtott élő ellenőrzőpróba nem alkot
egyetlen mért élő láncot. Az utóbbit ez a nézet nem kapcsolja az elemzőválaszhoz.
Minden MI-adat DRAFT marad; nincs automatikus PROVEN vagy számítási alkalmasság.
Az ACL és a hitelesített ellenőrző hiánya, valamint a helyi hash-ek digitális
hitelesítéstől való különbsége továbbra is korlát. A lezárt A/B/C mérés és a
korábbi értékelések változatlanok.

## Technikai Záróellenőrzés, 2026-11-12

A záróreview két konkrét programhibát reprodukált: egy teljes archívumkönyvtár
szimbolikus hivatkozása megkerülhette a kijelölt tár határát, illetve a WAL-módú
SQLite-snapshot csak olvasható megnyitása is segédfájlokat hozott létre. A javítás
a katalógus gyökerében tartja a feloldott elérést, és megnyitás előtt elutasítja
a nem önálló adatbázissnapshotot. Az eredeti bizonyítékokat nem alakítja át.

Az egyszeri teljes backendteszt-kör eredménye 1614 sikeres és 1 kihagyott teszt,
0-s kilépési kóddal, változatlan pytest-kivételekkel. A megőrzött eredmény offline
visszajátszásakor mindkét állítás és mind a négy saját forrás változatlan maradt.
A változatlan frontend és sikeres válaszformátum miatt a korábbi 42 frontendteszt,
build és asztali/mobil böngészőellenőrzés hash-azonossággal újrafelhasználható.

Ez olvasási, integritási és elkülönítési ellenőrzés, nem a válasz jelentésének
vagy általános modellminőségnek az újabb igazolása. Új modellhívás, emberi
minősítés, engedélyezés vagy költségfoglalás nem történt. A kizárólag helyi,
ACL nélküli prototípus és a helyi hash-katalógus korlátai változatlanok.
