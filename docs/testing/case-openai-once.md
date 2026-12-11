# Befagyasztott OpenAI-próba

Külön, CLI-ből indítható előkészítés és egyszeri végrehajtás. Nem új provider,
webvégpont vagy alapértelmezett modell. A meglévő Mock és Ollama működés megmarad.
Kiindulás: `9a6c0184dc38f8eab6e11d2cf0f483be65fcc934`.

## Kompatibilitás

Az `OpenAIProfile.service_tier` opcionális, támogatott explicit értéke `default`.
Kihagyott/null értéknél a profil szerializálásából és a kérésből is kimarad:
a korábbi profilhash és kérésbájtok változatlanok. Az explicit érték a pontos
kérésbe és a profilhash-be is bekerül, így az engedély kötése is követi.
A `temperature: null` továbbra sem jelent átadott temperature mezőt.

## Befagyasztás És Dry-run

A bundle tartalmazza a pontos API-kérést, profilt, változatlan kérdést és
forráscsomagot, a mentett keresést, eredeti szintetikus forrássnapshotot,
izolált SQLite-adatbázist, system/user szöveget és elkülönített értékelési feltételeket.
A `MANIFEST.json` mindezek és a futó kód hash-eit rögzíti. A kérés-, profil-
és manifesthash külön parancssori rögzítést kap; módosításkor a futtató blokkol.

```sh
python scripts/case_openai_once.py --dry-run \
  --bundle /absolute/local/bundle \
  --request-sha256 REQUEST_SHA256 \
  --profile-sha256 PROFILE_SHA256 \
  --manifest-sha256 MANIFEST_SHA256
```

A dry-run teljesen hálózatmentes; a processz kapcsolódási kísérleteit auditőr
tiltja, kulcsot nem olvas ki, engedélyt és költségfoglalást nem hoz létre.
A forrásadatbázis read-only módban nyílik meg. Nincs új keresés: a korábban
mentett keresésből a meglévő csomagépítő ellenőrzi újra az eredeti szegmenseket.
A teljes API-kérés a termékpromptból és változatlan userüzenetből újraépítve is
bájtpontosan egyezzen a befagyasztott testtel. A séma nem változik.

## Díjszint És Régió

A `service_tier: "default"` Standard feldolgozást kér; önmagában **nem** igazolja
a feldolgozás vagy tárolás földrajzi helyét, és nem ellenőrzi a projektet.
A jelen futtató kizárólag a meglévő globális
`https://api.openai.com/v1/chat/completions` adapterútvonalat használja.
Az API-kulcshoz tartozó projektet az operátornak kell azonosítania, és a projekt
Geography/Data residency beállítását kézzel ellenőriznie. Global esetén sem
állítunk egy konkrét országon belüli feldolgozást.

A `processing-attestation.pending.json` sablonban az emberi megerősítés hamis,
a projekt, időpont és felár nincs kitöltve. Tényleges ellenőrzés után külön
`processing-attestation.checked.json` fájlban rögzítendő a projekt hivatkozása,
a Global beállítás, a 0%-os regionális felár és az ellenőrzés tényleges ideje.
Név vagy hitelesített ellenőrző nincs automatikusan hozzárendelve. A nyilatkozat
24 órán belüli legyen, és a konkrét kérés-/profilhash-hez tartozzon.
Ez helyi operátori nyilatkozat, nem szolgáltatói/fiók-API-s igazolás.

Az előkészítéskor megvizsgált dokumentációban a regionális adatrezidencia-feldolgozás
felára az érintett modelleknél 10% volt. Ez a rögzített profilhoz felhasznált, dátumozott
információ, nem automatikusan frissített árígéret. Külön kezelendő a Standard díjszinttől.
Ismeretlen/régiós projekt vagy
nem nulla felár esetén a jelen Global-profilú próba blokkolt: nincs csendes
endpoint-, ár- vagy keretváltás. A keret matematikai elégségessége nem helyettesíti
a helyes profil és az adatküldési döntés külön jóváhagyását.

Források, ellenőrizve 2026-11-11:
[Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create),
[adatrezidencia](https://developers.openai.com/api/docs/guides/your-data),
[árak](https://developers.openai.com/api/docs/pricing).

## Későbbi Egyszeri Küldés

### Helyi Kulcs Beállítása Macen

A Terminal alkalmazásban `python scripts/openai_local_key.py setup` indítja a
kétszeri rejtett bevitelt. A kulcsot kizárólag a megjelenő, nem látható beviteli
kérésnél kell beilleszteni, nem parancssori argumentumként és nem chatüzenetben.
Nem interaktív terminálnál vagy nem biztosítható rejtett bevitelnél nincs mentés.
A program nem végez kulcsérvényességi vagy hálózati ellenőrzést.
Meglévő mentett vagy környezeti beállításnál előbb felkínálja a helyi cserét;
a nem/üres válasz érintetlenül hagyja a régi adatot. A setup és a check külön
parancs; a setup nem helyettesíthető puszta állapotellenőrzéssel.

A tároló egy felhasználói tároló a projekten kívül: a könyvtár
0700, a fájl 0600 jogosultságú, csak a saját felhasználóé, a repository-n kívül.
Ez helyi szövegfájl, **nem titkosított Kulcskarika-tárolás**. Azonos felhasználóként
futó programok hozzáférhetnek. A kulcs nem kerül Gitbe, parancstörténetbe vagy naplóba.

`python scripts/openai_local_key.py check` kizárólag a helyi beállítás állapotát
írja ki: nem mutat értéket, részletet, hosszt vagy kulcsfingerprintet. Az ismert
demóértékeket elutasítja. Az eredmény nem igazolja a kulcs API-s érvényességét.

A tartós helyi beállításból az alábbi indító adja át az értéket a meglévő futtató
processzkörnyezetébe, változatlan futtatói kapcsolókkal:

```sh
python scripts/openai_local_key.py run -- --execute-once --approve-send \
  --bundle /absolute/local/bundle \
  --request-sha256 REQUEST_SHA256 \
  --profile-sha256 PROFILE_SHA256 \
  --manifest-sha256 MANIFEST_SHA256 \
  --processing-attestation /absolute/local/bundle/processing-attestation.checked.json
```

Ez csak a korábban leírt külön engedély és projektellenőrzés után indítható.
Az indító nem ad hozzá automatikusan engedélyező kapcsolót. A nem üres
`OPENAI_API_KEY` környezeti érték elsőbbséget élvez; demóértéknél nincs csendes
visszaesés a mentett kulcsra. A továbbadott dry-runhoz nem olvas be kulcsot.
A közvetlen `case_openai_once.py` parancs továbbra is csak örökölt környezetből
kap kulcsot; a helyi fájl automatikus betöltéséhez a fenti indítót kell használni.
A befagyasztott kérés, profil, eredeti futtató és manifest hash-e változatlan.

### Folyamatra Korlátozott CA-beállítás

A `run` indító a saját Pythonjából tölti be a már telepített `certifi` csomagot.
Ha sem `SSL_CERT_FILE`, sem `SSL_CERT_DIR` nincs explicit megadva, a CA-fájlt
hálózatmentesen SSL-contextbe olvassa, majd az elérési útját `SSL_CERT_FILE` néven
csak az összeállított gyermekkörnyezetbe teszi. A szülő terminál környezete,
a rendszerbeállítás és a globális tanúsítványtár nem változik. Nincs letöltés.
A `certifi`-nek éppen a futtató Python környezetében kell elérhetőnek lennie;
hiánya blokkoló helyi előfeltétel, nem indít automatikus függőségtelepítést.

Meglévő explicit CA-fájl vagy CA-könyvtár mellett nincs automatikus certifi-felülírás
vagy másik tár hozzáadása. Üres, hiányzó vagy nem elérhető explicit útvonalnál az
indító a kulcsbetöltés és a gyermekfolyamat indítása előtt blokkol. A választott
CA tartalmi megfelelőségét és a távoli tanúsítványláncot továbbra is az SSL-ellenőrzés
dönti el. Tanúsítvány- vagy kiszolgálónév-ellenőrzés nem kapcsolódik ki.

A `setup` és `check` nem állít CA-környezetet. A `runner_environment()` külön,
kulcsbetöltés nélküli környezet-előkészítő, így a nem generáló kapcsolatpróba
ugyanazzal a környezetképzéssel futtatható; ez önmagában nem ad küldési engedélyt.
A közvetlen futtató nem kap ilyen beállítást az indító megkerülésével.

A CA-javítás 29 hálózatmentes teszttel ellenőrzött, kilépés 0; az egy gépspecifikus
kulcsbeviteli `.command` teszt nincs újrafuttatva. A helyi, külön engedélyezett
ellenőrzésben egy DNS-feloldás, egy TCP-kapcsolódás és egy sikeres TLS-kézfogás
történt az adapterrel azonos alapértelmezett SSL-contexttel, HTTP és kulcsbetöltés
nélkül. Ez kizárólag a jelenlegi TLS-kapcsolat működésének megfigyelése:
nem kulcs-, modellhozzáférési vagy generálási próba, és az eredeti futás okát
nem bizonyítja utólag. A konkrét környezet és eredmény helyi, Gitből kizárt rekord.

### Közvetlen Futtató

Csak külön felhasználói engedély után, a backendoldali `OPENAI_API_KEY` helyi
környezeti beállításával. A kulcs ne legyen parancssori argumentum vagy fájlba
írt bizonyíték. Az alábbi parancs **tényleges küldést** kezdeményez:

```sh
python scripts/case_openai_once.py --execute-once --approve-send \
  --bundle /absolute/local/bundle \
  --request-sha256 REQUEST_SHA256 \
  --profile-sha256 PROFILE_SHA256 \
  --manifest-sha256 MANIFEST_SHA256 \
  --processing-attestation /absolute/local/bundle/processing-attestation.checked.json
```

A futtató közvetlenül előtte újra ellenőrzi a kérést, kódot, profilt, forrásokat,
kontextusbecslést és költségkeretet. A meglévő `authorize_openai_call` hozza létre
az új egyszeri engedélyt és a tartós foglalást; az engedély a feldolgozási
nyilatkozat hash-ét is rögzíti. Az adapter `send_prepared` a befagyasztott bájtokat
küldi. Nincs böngészős snapshot, új keresés, retry, fallback vagy válaszjavító hívás.
A munkafához kötött közös helyi futásállapot-tár tárban budget-ID-nként
kizárólagos indítási rekord készül. Egy bundle-másolat sem nullázza a közös
foglalást vagy a már megkísérelt indítást. Hiba esetén sem szabad törléssel vagy
új munkafából futtatással megkerülni ezt vagy a költségnaplót.

A nyers válasz, engedélyhasználat, idő/tokenadatok és tárolt DRAFT az elkülönített
a helyi bizonyítéktár futásspecifikus könyvtára könyvtárba kerül.
A normál elemzővel közös `accept_case_proposal` ellenőrzi a hash-eket, azonosítókat,
saját forrásokat és az eredeti szegmenseket. Nem állít szemantikai támogatottságot.
Ismeretlen forrás, hibás séma, eltérő visszaadott modell/díjszint, csonkolás és
timeout nem lesz sikeres elemzés; a foglalás nem szabadul fel automatikusan.
Az első, a keresésével azonos azonosítójú futás a meglévő `read_case_evidence`
ellenőrzésével olvasható, ugyanarra a helyi uploads tárra konfigurálva. A külön
CLI-folytatás új futásazonosító mellett őrzi a régi keresésazonosítót: ennek
visszaolvasási felülete most a saját mentett JSON-bizonyítéka, nem a normál HTTP-
előzményvégpont. Utóbbi szigorú munkamenet-/keresésazonossági ellenőrzését nem
lazítottuk. A CLI-folytatáshoz HTTP-/felületi bekötés nem készült.

## Titokmentes Hibadiagnosztika

Az adapter opcionális `diagnostic_observer` callbackje az egyszeri futtató által is
használt `authorize_openai_call` útvonalon a próba saját könyvtárába menti az
`error-diagnostics.json` fájlt. A normál OpenAI-csomagelemző ugyanazt a bekötést
használja. A mentés a meglévő, atomi és felülírást tiltó helyi JSON-mentővel történik.

Kizárólag az alábbi mezők szerepelhetnek benne, ténylegesen rendelkezésre álló adat esetén:

- `exception_type`: ismert kivételosztályok rögzített listájából;
- `reason_type`: az `URLError.reason` ismert típusa, a tartalma nélkül;
- `errno`: rendelkezésre álló valódi egész szám; logikai érték vagy szöveg nem konvertálódik;
- `verify_code`: tanúsítvány-ellenőrzési hibánál rendelkezésre álló egész szám;
- `http_status`: HTTP-hibánál valódi egész szám 100 és 599 között;
- `request_id`: kizárólag az `x-request-id` fejlécből, egyetlen érték esetén.

A request ID helyi elfogadási alakja `req_` és utána 1–124 ASCII betű vagy szám,
legfeljebb 128 karakteren. Ez szándékosan konzervatív helyi szabály, nem minden
lehetséges szolgáltatói azonosító elfogadásának ígérete. Duplikált fejléc, hibás alak,
vezérlőkarakter, túl hosszú érték vagy az aktuális kulcsot tartalmazó érték kimarad.
Ismeretlen kivételosztály neve sem kerül át tetszőleges szövegként. A hiányzó mező
kimarad; a program nem gyárt helyette gyökérokot vagy bizonyossági minősítést.

Nincs nyers kivételszöveg, traceback, teljes fejléc, Authorization-adat,
proxyhitelesítés vagy környezeti változó a diagnosztikában. A meglévő nyersválasz-
megőrzés és kulcsvisszhang-kezelés nem változik. A diagnosztikai mentés hibája nem
cseréli le az eredeti szolgáltatói hibát; ilyen esetben a diagnosztikai fájl hiányozhat.

A kérésbájtok, profil, hibastátuszok, engedély és foglalási szabályok nem változnak.
A megőrzött korábbi futás nem kap utólag kikövetkeztetett mezőt. A módosított futtatókód
miatt a régi kódmanifest ellenőrzése a továbbiakban eltérést jelezne: a korábbi lockot
nem írjuk át, az elfogyasztott engedélyt és foglalást nem állítjuk vissza.

## Ellenőrzések És Fájlok

### Külön Jóváhagyható Kézi Folytatás

Egy korábban lezárt küldési kísérlet után új, kézzel jóváhagyandó futás készíthető
`frozen_case_openai_continuation_v1` manifesttel. Ez nem automatikus retry.
A profilból kizárólag a `total_limit_usd` emelhető; a budget-ID, a kérésenkénti
plafon, a modell, árak, paraméterek és a pontos API-kérés változatlanok maradnak.
Az emelés nincs aktiválva a puszta profilfájl vagy dry-run létrehozásával.

A manifest rögzíti a teljes előző profilt, a korábbi eredmény és költségnapló
hash-ét, a megőrzött foglalást és egy új, kizárólagos helyi indításazonosítót.
A korábbi engedély felhasználását és az eredmény–engedély–napló összetartozását
ellenőrzi. A korábbi tételek nem íródnak át és nem szabadulnak fel: az új tétel
ugyanabba a naplóba fűződhet, zárolás és fsync mellett, a korábbi prefix hash-ének
ellenőrzése után. Párhuzamos vagy megismételt folytatásból legfeljebb egy foglalhat.
A normál HTTP-/providerútvonal továbbra sem fogad el puszta profilcserével keretemelést.
A jelenlegi folytatási szerződés egyetlen korábbi naplótételt követő egy új futásra
korlátozott; nem általános, tetszőleges számú keretemelési rendszer.

A folytatás külön eredménykönyvtárat kap; a forrásul szolgáló eredeti keresés
azonosítója a mentett metaadatban megmarad. A forráscsomag, a userüzenet és az
API-kérés azonosítói nem változnak ettől. A manifest a javított helyi kulcs-/CA-indító
hash-ét is zárolhatja. A konkrét kérés-, profil- és manifesthash új jóváhagyást,
az új profilhoz kötött feldolgozási nyilatkozatot és friss küldés előtti ellenőrzést igényel.

A fejlesztési ellenőrzésben 139 célzott teszt sikeres, 1 gépspecifikus teszt kihagyott,
kilépés 0. A folytatás tesztengedélyei és tesztfoglalásai izolált pytest-tárban vannak;
a valódi korábbi futás nem kap új rekordot. A hálózatmentes CLI dry-run ellenőrzi a
jelöltet és a meglévő keretet, de nem ad engedélyt és nem foglal. A korábbi foglalás
ismeretlen tényleges számlázási státusza változatlan; nem kezelhető nulla költségként.

### Lezárt Szintetikus Megfigyelés

A 2026-11-11-i, kifejezetten jóváhagyott új szintetikus futás technikailag sikeres:
a befagyasztott API-bájtok egyeztek, a kért és visszaadott modell, illetve díjszint
azonos volt, a válasz megfelelt a sémának, és két forráshoz kötött DRAFT állítás
keletkezett. A lezárási ok `stop`. Egy küldés történt, új keresés, retry vagy fallback nélkül.

Ettől külön az MI-előértékelés szerint mind a javasolt összeg, mind a határozatmintában
rögzített összeg megjelent a saját szerepével, saját összegmondatával és a szintetikus
jelleget jelző saját címsorhivatkozással. A nyers állítások szövege és hozzárendelése
a tároláskor megmaradt; az adatot nem a program pótolta. Nem volt tömeges ismétlés,
csonkolás vagy valódi elfogadást állító következtetés. Az emberi minősítések üresek,
a modell confidence-értéke nem minősült bizonyításnak vagy hitelesített valószínűségnek.

| Technikai / pénzügyi adat | Megfigyelt érték |
| --- | --- |
| Szolgáltatói bemeneti / kimeneti / összes token | 2 910 / 338 / 3 248 |
| Kimeneti reasoning token | 0 |
| Cache-write token, a bemeneti részletezésben | 2 907; nem adandó újra az összeshez |
| CLI teljes ideje / szolgáltatási végrehajtás | 6,850070 s / 6 448 ms; nem külön mért tiszta generálási idő |
| Profilárakkal számított használati költség | 0,010655 USD; nem számla vagy igazolt terhelés |
| Megőrzött korábbi / új / összes foglalás | 0,128 / 0,128 / 0,256 USD |
| Tényleges számlázás | Nem ellenőrzött; a korábbi futás költsége továbbra is ismeretlen |

A számított költség alapja a befagyasztott profil konzervatív 2,50 USD/millió bemeneti
és 10 USD/millió kimeneti tokenrátája. Ez nem tényleges számlázási igazolás vagy
jövőbeli árígéret; a foglalásokból nem történt automatikus visszatérítés.

A kis, ismert, előkészített szintetikus eset nem független validáció, nem általános
modell- vagy RAG-minőségmérés, és nem bizonyít intézményi használatra való alkalmasságot.
Nem volt többmodell- vagy prompt-összehasonlítás. Az első sikertelen küldési kísérlet,
az utána külön engedélyezett nem generáló TLS-próbák és a sikeres új küldés külön
esemény marad: a később megfigyelt és javított CA-hiány nem bizonyítja visszamenőleg
az eredeti `FAILED_provider_unavailable` gyökérokát.

A részletes kérések, nyers válaszok, engedélyek, profilpéldányok, költségnapló,
forrássnapshotok és emberi nyilatkozatok Gitből kizárt helyi bizonyítékok. A megosztható
dokumentáció csak az összesítést közli, nem ezeket az állományokat vagy azonosítóikat.

A célzott OpenAI-, csomagelemző- és régi pénzügyi adaptertesztek együtt
97 sikeres ellenőrzést teljesítettek, kilépés 0. Ezek helyettesített HTTP- és
programtesztek, nem élő kompatibilitási vagy válaszminőségi mérések.
A külön helyi kulcsbetöltő helyi körében 21 offline teszt sikeres: rejtett bevitel, privát
mentés, demóérték elutasítása, titokmentes állapotjelzés, környezeti átadás és
a dry-run kulcsbetöltés nélküli továbbítása. Valódi vezérlő terminálon is ellenőrzött
a két rejtett bevitel, a meglévő adat cseréje/elutasítása és a gépspecifikus
`.command` setup-indító. Utóbbi csak explicit helyi indítóútvonallal tesztelt,
általános CI-ben kihagyható. Valódi kulcsot nem használtak.
Ruff lint és formátumellenőrzés szükséges. Frontend nem változott.

A hibadiagnosztika után a három érintett adapter-/csomagtesztmodulban
100 teszt sikeres, a folyamat kilépése 0. A hálózati kapcsolódást és DNS-feloldást
a tesztfolyamat külön tiltja; kizárólag szintetikus helyettesített hibák szerepelnek.
DNS-, TLS-, kapcsolódási és HTTP-hibák, request-ID ellenőrzés, titokkizárás és
diagnosztikai mentési hiba is ellenőrzött. A szintetikus egyszeri futások kizárólag
izolált pytest-könyvtárban hoznak létre tesztengedélyt és tesztfoglalást; a valódi,
korábban felhasznált rekordhoz nem férnek hozzá. A backend teljes Ruff lint- és
formátumellenőrzése sikeres. Ezek nem új élő futások vagy minőségmérések.

Publikálható változásjegyzék (most nincs commit/push):

```text
backend/app/ai/openai_provider.py
backend/app/services/evidence_openai.py
backend/app/services/case_evidence_analysis.py
backend/app/services/case_evidence_prepared.py
backend/tests/test_case_evidence_openai.py
backend/tests/test_openai_error_diagnostics.py
scripts/case_openai_once.py
scripts/openai_local_key.py
backend/tests/test_openai_local_key.py
docs/testing/case-openai-once.md
```

Kizárólag generikus kód, szintetikus tesztek és dokumentáció. A tényleges bundle,
profil, nyilatkozat, exportált kérés és adatbázis Gitből kizárt helyi anyag marad.
A helyi prototípusban nincs ACL/hitelesített operátor. Minden MI-eredmény DRAFT,
az emberi tartalmi értékelés külön és kitöltetlen; nincs automatikus PROVEN vagy
számítási alkalmasság. A lezárt mérések, v7 és az audit nem változik.
