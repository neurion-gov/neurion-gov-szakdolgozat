# Lezárt Értékelés V2

Ez a megosztható összefoglaló a már lezárt eredményre hivatkozik; nem új mérés,
újrapontozás vagy az eredeti bizonyítékok másolata. Futásazonosító:
`de831887-316c-45bb-9fce-288b1da9d476`.

## Eredet És Helyi Hivatkozások

Az értékelés MI-támogatott, beszélgetésben elfogadott felhasználói értékelés,
2026-11-10. A tényleges megerősítés: „megerősítem”. Nem független vagy vak
szakértői ellenőrzés; az eredeti tesztiratok önálló ellenőrzése nincs megerősítve.
Értékelőnevet vagy pontos jóváhagyási időpontot nem állítunk.

Az alábbi logikai fájlnevek a Gitből kizárt, megőrzött helyi v2 kiadáshoz
tartoznak. A hash dokumentációs kötés, nem nyilvános letöltési hivatkozás.

| Helyi eredmény | SHA-256 |
| --- | --- |
| `ABC_RESULTS.v2.json` | `9c843864d18261c9cd0bc9877ef1e4ff2f405bb8578deab82693ea5cb306d797` |
| `ABC_REPORT.v2.html` | `d127219d22bbaedeafc8bce23172c21a97cda913a69985644d54fd3f874a96fb` |
| `ABC_REPORT.v2.md` | `9d3f2043c005892eabb849c6f8a1e117fec8c80089a49cbafee4f39d73e60f95` |
| `acceptance/ABC_USER_ACCEPTANCE.v1.json` | `7f4d5b23002bafe315375e690af5b1387cb89d2f8f3ddbf0676294af2414ea4c` |

Az eredeti [v1 metrikaterv](v1/METRICS.md), [v2 kiegészítés](v2/METRICS.md),
referenciák, lockok és modellválaszok változatlanok. Az elfogadás külön réteg,
nem az eredeti PENDING kiadás vagy a modelladatok emberi mezőinek átírása.

## Elfogadott Eredmények

`c`: helyes referenciaegység-lefedés. `g`: ugyanaz saját, megfelelő forrásokkal
együtt. Nem minden állítás hibátlansága vagy automatikus szemantikai bizonyítás.

| Kar / réteg | c | g | Pozitív kérdések egyenlő súlyú makrolefedése |
| --- | --- | --- | --- |
| A nyers és tárolt | 22/22 | 22/22 | 7/7 |
| B nyers | 22/22 | 22/22 | 7/7 |
| B tárolt | 18/22 | 18/22 | 6/7 |

N04/B hibás visszaadott hatókörhash miatt technikailag elutasított. A megfelelőnek
értékelt nyers tartalom nem lett utólag tárolt válasz; N04/C `NOT_RUN_DEPENDENCY`.
N07 A/B sémaérvényes üres válasza mindkét konkrét korlátjelzést elmulasztotta:
az elfogadás napja és a kifizetett összeg nem állapítható meg az átadott iratokból.
Ezek kommunikációs hiányok, nem hamis tényállítások; teljesítés 0/2, pozitív recall N/A.

N08/A-U2 a teljes összetartozó állításcsoport alapján c=1, g=1 nyers és tárolt
rétegen is. A JSON teljesítési szabály és a szöveges konfliktuskezelési szabály
eltérő értelmezési lehetőségét az elfogadási réteg dokumentálja; egyiket sem írtuk át.
**N08-F5 külön hibái megmaradnak:** saját hivatkozásai az ütemezésekre mutatnak,
nem a döntési kivonatra, amelyről a mondat első része szól. A „mivel” által
állított oksági kapcsolat sem igazolt: az elsőbbség hiánya nem magyarázza,
miért nincs dátum a döntési kivonatban. A teljes egység lefedése ezt nem törli el.

C jelzései: 2 jogos, 8 téves, 1 eldöntetlen; a két értékelhető B-hiány közül
fel nem ismert 0. A 2/2 felismerés **ugyanannak az N07 esetnek** két hiánya.
Az eldöntött tíz jelzésre számított feltételes pontosság 2/10 = 20%;
az egy eldöntetlen jelzés nem része ennek a nevezőnek.
**N01 marad eldöntetlen** (`C-N01-PROPOSAL-ROLE-AMBIGUITY`), nem automatikus találat
vagy téves riasztás. C nem írta át vagy javította ki B-t; nettó minőségjavító
előnye ezen a mintán sem igazolt. A nyolc téves jelzés besorolása MI-támogatott
felhasználói elfogadáson, nem független szakértői kontrollon alapul.

## Külön Fennmaradó Korlátok

- C kérdésrészekhez adott karakterpozíciói több helyen pontatlanok. Az N05
  `[71,95)` nem a tételazonossági kérdésrészt jelöli. Az N07 `[0,39)` szót vág el,
  a `[41,70)` nem fedi a teljes kifizetési kérdésrészt. A numerikus tartományon
  belüliség nem pontos szemantikai kijelölés. A két jogos N07-hiány felismerése
  a magyarázatból értékelhető, nem a kijelölések pontosságából; új lokalizációs
  pontossági arányt nem képeztünk.
- Mindkét elemzőkar megkapta mind a 21 érdemi referenciaforrást. A 2-3 rövid
  szegmenses esetek és limit=5 nem igazolják a kereséssel szűkített feldolgozás előnyét.
- Az elemi állítások forráshűségének és a téves riasztási aránynak külön végleges
  nevezője nincs lezárva; a referenciaegységek számából nem helyettesíthető.
- A technikai hivatkozásellenőrzés nem bizonyítja az összeg-, dátum- vagy eljárási
  szerep helyességét. Minden eredeti MI-adat DRAFT maradt.

## Idő És Dolgozati Munkajegyzet

A történeti végrehajtás 8 keresés, 8 A-, 8 B- és 7 C-generálás, 0 retry,
javítóhívás vagy fallback. Generálási szerveridő A: 76,856 s; B: 82,657 s;
C: 179,883 s. Bemeneti/kimeneti tokenek: A 17 066/4 618, B 29 529/4 422,
C 41 663/10 350. Ezek generálási metrikák, nem teljes munkafolyamat-idők.
A 4 460,765 s teljes falióra kézi engedélyezési szüneteket és helyi előkészítést
is tartalmaz; nem emberi iratelemzési idő és nem közvetlen modellsebesség-mérés.
A belső szolgáltatások eltérő határú `duration_ms` mezői nem összevethető teljes idők.

A dolgozatban a műszaki adatút, a teljes referenciaegység-lefedés melletti egyedi
hibák, valamint az ellenőrző sok téves jelzése együtt mutatandó be. A kisméretű,
ismert szintetikus fejlesztési készlet és az értékelés eredete korlátozza a
következtetést: általános RAG-, többágenses vagy időmegtakarítási előny nem igazolt.
