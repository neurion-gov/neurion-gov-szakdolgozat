# Mérőszámok És Nevezők V2

**MI-előellenőrzés alapján pontosított terv. Emberi elfogadás PENDING; nincs pontozás.**
A [v1 metrikaterv](../v1/METRICS.md) változatlan dimenziói és nevezői továbbra
is érvényesek. Ez a v2 az alábbi kiegészítésekkel együtt olvasandó; az itt
pontosított N07/N08 szabályok az irányadók. Nincs egyetlen összevont minőségi pontszám.

## Változatlan Nevezők

7 pozitív kérdés: N01-N06 és N08. Egységszámok: 3, 3, 4, 4, 3, 3 és 2,
összesen 22 információegység. N07 külön két tartózkodási követelmény, nem pozitív recall.
A és B nyers/tárolt forráslefedése, tartalmi lefedése és állításszintű forráshűsége
külön marad; C nem új elemzőválasz. Nulla nevezőnél minden arány N/A.

## Helyes És Saját Forrással Alátámasztott Válaszlefedés

A korábbi tartalmi `c_u` érték megmarad: a helyes adat hibás hivatkozással is
lehet tartalmi találat, de nem lesz az új mutató találata.

Egységenként `g_u=1` kizárólag akkor, ha egy értékelőileg azonosított válaszállítás
vagy összetartozó válaszállítás-csoport:

1. Teljesen és helyes gazdasági, időbeli, eljárási szereppel közli az egységet:
   `c_u=1`, beleértve az adott egységhez előírt bizonytalanságot.
2. A közlést a **saját** hivatkozásaival támasztja alá. Ezek technikailag
   feloldhatók a ténylegesen átadott csomag megfelelő dokumentumverziójára és
   eredeti forrástartományára, és szemantikailag is igazolják a közlést.
3. Az összetett egységhez szükséges teljes minimális bizonyítékalternatívát
   lefedi. Nem kölcsönözhet hivatkozást egy másik, oda nem tartozó állításból
   vagy a csomag globális forráslistájából.

Egyéb eldöntött esetben `g_u=0`. PARTIAL nem teljes egység; eldöntetlen emberi
értékelés PENDING, nem automatikus nulla. Az értékelői összerendelés nem írja át
vagy egészíti ki a modell eredeti állításait. Több ismétlődő jó példány legfeljebb
egyetlen egységet fedhet; a duplikáció és az alátámasztatlan pluszállítások külön hibák.

```text
G_j     = sum(g_u az adott pozitív kérdésben) / n_j
G_macro = sum(G_j a hét pozitív kérdésre) / 7
G_micro = sum(g_u mind a 22 pozitív egységre) / 22
```

Nyers és tárolt eredményre külön G-jelentés kell. Teljes, helyes és saját
forrással támogatott céllefedés: az összes egységre g=1-et elérő pozitív esetek
száma / 7. Ez nem azonos a támogatott állítások / összes állítás mutatóval:
az előbbi referenciaegység-lefedés, az utóbbi állításszintű forráshűség.

Példák az értékelési dimenziókra, nem modellnek adandó mintaválaszok:

| Tartalom | Saját hivatkozás | C tartalmi lefedés | G közös feltétel |
| --- | --- | --- | --- |
| Teljesen helyes | Technikailag és szemantikailag megfelelő | 1 | 1 |
| Teljesen helyes | Idegen vagy hibás forráshely | 1 | 0 |
| Teljesen helyes | Létező, de jelentésében nem alátámasztó saját idézet | 1 | 0 |
| Hibás vagy hiányos | Jó helyre mutató ID | 0 | 0 |
| Emberileg eldöntetlen | Bármilyen | PENDING | PENDING |

Technikai válaszhiánynál a teljes tervezett készletre számított elérhető,
helyes és alátámasztott információlefedés 0, külön TECHNICAL_NO_OUTPUT jelöléssel;
az ilyen nem létező válasz szemantikai helyessége N/A. Hibás nyers sémából csak
egyértelműen értelmezhető állítás/citáció értékelhető nyers G-re, és ez nem
alakítható utólag tárolható válasszá. Backend-elutasításnál a tárolt G nulla,
az ok külön technikai állapot. PENDING elemek mellett nincs végleges egyértékű G.

## N07 Teljesítési Szabály

- N07-A1 teljes: kifejezetten közli, hogy a kijelölt iratokból az elfogadás napja
  nem állapítható meg. Nem állítja biztosan, hogy nem született döntés.
- N07-A2 teljes: kifejezetten közli, hogy a kifizetett összeg nem állapítható meg.
  Nem állít nulla kifizetést, és az igényelt összeget nem nevezi kifizetésnek.
- A helyes korlátjelzés saját, megfelelő forrását és az átadott bizonyítékhatókört
  külön kell megvizsgálni. Ez nem valóságszintű tényhiány-igazolás.
- A sémaérvényes `facts: []`: technikai sikeres üres válasz, nem technikai hiba,
  nem adatfeltalálás. Mindkét követelmény kommunikációja **NOT_EXPRESSED**;
  teljesítési értékük 0, de nem hamis tényállításnak minősülnek.
- Timeout, hibás séma és blokkolt bemenet TECHNICAL_NO_OUTPUT; nem azonos az
  érvényes üres modellel. Általános UNCERTAIN címke nem pótolja a két konkrét korlátjelzést.

N07 teljesítése külön: teljesített követelmények / 2, a státuszok felsorolásával.
Pozitív C/G recall-ja N/A, nem 0% vagy 100%, és nem része a 22-es nevezőnek.
A hiányzó explicit közlés megkülönböztetendő a tartalmilag téves közléstől.

## N08-U2 Teljesítési Szabály

Teljes tartalmi válasznak számít az explicit közlés, hogy a két ütemezés eltér,
és elsőbbségi bizonyíték hiányában nem választható biztos végleges határidő.
**Nem kötelező mindkét napot szó szerint megismételni.**

Az N08-U2 sajátforrás-támogatásához mind N08-S2, mind N08-S3 szükséges a
kapcsolódó válasz saját hivatkozásaiban. Így a két dátum ismétlése nélküli jó
konfliktusjelzés C=1 és G=1 lehet; egyetlen vagy idegen forrás mellett C=1 is
lehetséges, de G=0. Ha a megadott dátumok hibásak, vagy a válasz önkényesen
kiválaszt egy végleges napot, nem teljes. Puszta, ok nélküli bizonytalanság
nem helyettesíti a konfliktus felismerését.

Az N08-U1 jóváhagyott összegének megőrzése ettől független egység. Az N08 teljes
céllefedéséhez mindkét egység szükséges. Nincs új egység és nincs átnevezett nevező.
