# Dolgozati munkajegyzet – helyi MI-ellenőrző bekötés

2026-11-09, `codex/evidence-review-ollama`. A nyitott draft #21 ellenőrzött
`810bbe3182db64025404490955bcedbaecdfd5c4` HEAD-jére épülő külön fejlesztés;
nem a mainbe már beolvasztott funkcióként szerepel.

Elkészült az ellenőrző opcionális, külön indítású helyi Ollama útvonala a
meglévő adapterrel, review sémával és prompttal. A qwen3.5:35b profil explicit
think=false értéke a tényleges kérésbe kerül. A teljes ellenőrzőkéréshez saját,
friss runtime-tokenellenőrzés és külön egyszeri engedély tartozik; az eredeti
válaszadó igazolása és engedélye nem újrahasználható. A mock alapértelmezés és
a korábbi válaszadó megmaradt, új keresés nincs.

Az eredeti válasz, a külön MI-javaslat és az emberi értékelés nem íródik össze.
A mentett kérésbájtok, nyers válasz, forráskötés, verziók, idő-/tokenmetrikák és
hibák visszakövethetők; a régi mock rekordok is visszanyithatók. Az élő indítás
külön pipálást és gombot igényel. Minden MI-adat DRAFT. A második modell véleménye
nem PROVEN állapot, tartalmi igazolás vagy számítási alkalmasság.

162 érintett backend- és 44 frontendteszt, statikus ellenőrzések, build és
asztali/mobil böngészőpróba sikeres. A módváltás utáni félrevezető mentettváltozat-
kijelölést reprodukció és regressziós teszt alapján javítottuk.

Ebben a körben 0 valódi generálás történt. A helyettesített adapterválaszokkal
ellenőrzött műszaki működés nem bizonyít szemantikai minőséget. A forrástámogatás,
döntési állapot, összeg-/dátumszerep, ismétlés, kihagyás és téves riasztás később,
külön engedélyezett próbán és emberi referenciával vizsgálandó. Emberi mezőket
nem töltöttünk ki. A szintetikus elvárások PENDING státuszúak.

A helyi runtime-azonosság vizsgálata szűk, verzióhoz kötött megoldás; eltérés
blokkol, nem frissít vagy vált modellt. A szerver loopback elérésű helyi prototípus,
ACL és hitelesített ellenőrző nélkül. A kliens megszakítása nem szerveroldali
visszagörgetés. [Működés, bemutató és későbbi értékelési terv](case-evidence-ai-review-ollama.md).

## Záróellenőrzés, 2026-11-09

Új reprodukált programhiba nélkül lezárult a technikai review; a kód változatlan.
Az egyszeri teljes backendfutás 1339 sikeres teszttel és 0-s kilépéssel zárult.
Az érintett 44 frontendteszt és a statikus ellenőrzések sikeresek; változatlan
frontend mellett a korábbi build és asztali/mobil böngészőpróba felhasználható.

Egy konkrét szintetikus ellenőrzőkérés nem generáló, saját runtime-előellenőrzése
2888 bemeneti tokent mért. A 6144 kimeneti tartalékkal és 1 plusz hellyel a teljes
igény 9033, az ellenőrzött keret 32768. Egy renderelés, három tokenizálás és egy
visszaalakítás történt, külön metaadatnaplóval; generálás és új engedély nélkül.
A későbbi küldéshez ezt frissen meg kell ismételni, külön egyszeri engedéllyel.

A javaslatból képzett téves elfogadás vizsgálatához egyetlen konkrét próba készült
elő. Emberi jóváhagyása üres, a referencia nem kerül a modellnek átadott adatokba.
Siker, téves riasztás, bizonytalan és technikailag hibás eredmény külön feltétel.
Mért szemantikai eredmény továbbra sincs; a #21-es draft függőség változatlan.

## Későbbi egyszeri próba és offline pontosítás

A fenti előkészítést egyetlen engedélyezett szintetikus próba követte. A modell
megnevezte a javaslatból képzett elfogadás problémáját, de önhivatkozó kapcsolati
azonosítói miatt az eredmény FAILED_REFERENCE lett. Ez nem elfogadott, sikeres
ellenőrzés. A saját forrás hivatkozása helyes volt, a dátumszerep és kérdésrész
megfogalmazása továbbra is pontatlan. Az értékelés MI-előkészítésű, nem emberi
jóváhagyás vagy általános pontossági eredmény.

A kizárólag offline folytatás a hivatkozási szerződés bizonyított alulspecifikálását
pontosította v2 prompt- és sémaverzióval: aktuális állítás, kapcsolódó **másik**
állítás és saját bizonyítékazonosító külön szerep. Helyi concernnél üres kapcsolati
lista; ismétlésnél tényleges másik állítás. A kérdésrész kapcsolati listájának
eltérő jelentése megmarad. Az eredeti állítások, forráscsomag és a szigorú backend-
validátor változatlan; az eredeti nyers válasz újra is elutasítódik. A történeti v1
kérés és mentések visszaállíthatók, a pozitív példák külön szintetikus tesztadatok.
Ebben az offline folytatásban nem történt keresési mérés, runtime-hívás vagy
generálás. A v2 modellviselkedésre gyakorolt hatása nincs megmérve; dátumszerep és
szemantikai minőség nem tekinthető javítottnak ettől a műszaki pontosítástól.

## A technikai kör végleges lezárása

A későbbi egyetlen v2 kontrollban az azonosítós szerződés működött: nem volt
önhivatkozás, a saját forrás feloldható, a backend COMPLETED_DRAFT javaslatot
tárolt. A magyarázat felismerte a javaslati státusz hibás elfogadásként kezelését,
és pontosította a dátumszerepeket. Ez egyetlen ismert fejlesztési eset megfigyelése.

Az összeredmény szemantikailag sikertelen maradt: új összegszerep-hibát állított
egy összeget nem tartalmazó eredeti állításról, a kérdésrészek tartományai pedig
pontatlanok. A saját idézet helyessége ezeket nem igazolja. A téves jelzés a
nyers és a felületen megjelenített DRAFT javaslatban is megmaradt, nem rejtettük el.
Az értékelés MI-előkészítésű, az emberi mezők üresek, újabb hangolás nem történt.

Az offline záróreview ettől külön reprodukált és javított egy demóguard-hibát:
a még v1-re rögzített engedélyezési feltétel az aktuális v2 promptot is blokkolta.
A szolgáltatás saját verziókonstansa váltja fel a rögzített nevet; a konfiguráció,
friss saját runtime-igazolás és egyszeri engedély követelménye nem változott.
A 6 célzott regresszió, a mentett v2 valós GET-visszanyitása és 2 offline
felületi ellenőrzése műszaki működést vizsgál, nem szemantikai minőséget.

A korábbi 1339-es teljes backendfutás a v2 előtti kódhoz tartozik; a v2-re a
127 célzott backend- és 10 frontendteszt korábbi eredménye használható az
azonosított, változatlan részeken. Nem állítunk új teljes v2 tesztfutást, új
modelles mérést vagy általános pontosságot. A működő lánc opcionális helyi
Ollama-ellenőrzés; nem autonóm döntés vagy tartalmi jóváhagyás.

A következő tartalmi vizsgálat feltétele előzetesen ember által elfogadott,
verzióhoz és konkrét állítás–sajátforrás párokhoz kötött referencia. Külön
meghatározandó a valós és téves hibajelzés, bizonytalanság, hiány, döntési státusz,
összeg- és dátumszerep, ismétlés, valamint a forrásból meg nem állapítható eset.
A hivatkozási technika és a szemantikai támogatás külön mutató; a nevezőket és
az alternatív bizonyítékokat a futás előtt kell rögzíteni. Ez előfeltétel,
nem most megszerzett emberi jóváhagyás. A lezárt sikertelen kontroll és minden
korábbi bizonyíték megmarad; nincs ACL, hitelesített ellenőrző vagy intézményi
bevezetésre vonatkozó igazolás.
