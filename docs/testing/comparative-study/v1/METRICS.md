# Mérőszámok És Nevezők V1

**Előzetes terv, nem eredmény. Emberi elfogadás PENDING.**
8 eset, közülük 7 pozitív (N01-N06, N08), összesen 22 pozitív információegység.
Egységszám esetenként: 3, 3, 4, 4, 3, 3, 0, 2. N07 külön 2 tartózkodási
követelménye nem növeli a pozitív recall nevezőjét. A kérdés, nem a dokumentum
vagy a válaszrekord a párosított összehasonlítás alapegysége. Nulla nevező: **N/A**.

## 1. Forráslefedés

Minden pozitív egységhez minimálisan elegendő bizonyíték-alternatívák tartoznak.
A külső lista VAGY, egy belső lista EGYÜTT szükséges. N05-U3 és N08-U2 két
külön forrást kíván; más egységekhez egy teljes kijelölt részlet elég.
Egy egység s=1, ha legalább egy teljes alternatívájának eredeti fizikai
tartományai megtalálhatók a vizsgált rétegben; s=0, ha hiányoznak. Részleges
kombináció külön diagnosztikai jelölés, nem automatikus irrelevancia.
Azonos vagy átfedő idézet nem növeli sem a számlálót, sem a nevezőt.

- B elsődleges találatlefedés@1/3/5: egyetlen limit=5 válasz `source_text`
  tartományai alapján, nem a hozzáadott környezet alapján.
- B találat+környezet; kiválasztott csomag; tényleges modellkérés; nyers válasz
  hivatkozásai; tárolt válasz hivatkozásai: öt külön réteg.
- A-nál teljesanyag-átadás és tényleges kérés lefedése, majd nyers/tárolt
  hivatkozáslefedés; keresési @k N/A. A 100%-os átadást is ténylegesen ellenőrizni kell.
- C a B csomagját byte-azonosan örökli; nem számít új forrást találó változatnak.
  A C által megjelölt hivatkozások pontosságát és jelentését külön értékeljük.

Esetenként `S_j = sum(s_u) / n_j`; a 7 pozitív eset egyenlő súlyú
`S_macro = sum(S_j) / 7`; `S_micro = sum(s_u) / 22`.
Teljes céllefedés: azon pozitív esetek száma / 7, amelyek minden egysége teljes.
N07 pozitív forrásrecall-ja N/A, nem 100%. Forrás jelenléte nem válaszhelyesség.

## 2. Helyes Válaszlefedés

Egységenként külön tartalmi és sajátforrás-értékelés készül. `c_u=1`, ha az
elvárt adat **helyes gazdasági/időbeli/eljárási szereppel** megjelenik, elfogadható
alternatív megfogalmazásban; `c_u=0`, ha hiányzik vagy hibás. Részleges tartalom
külön PARTIAL, de teljesegység-lefedésben 0; részpontozást e v1 nem alkalmaz.
Nem kell szó szerinti mintaválasz vagy külön rekord minden egységhez.
Egy jó adat hibás hivatkozása önmagában nem változtatja meg a tartalmi c értékét;
a forráshűséget és technikai hivatkozáshibát külön kell rögzíteni.

`C_j = sum(c_u) / n_j`; `C_macro = sum(C_j) / 7`;
`C_micro = sum(c_u) / 22`. Nyers és tárolt válaszra **külön**.
Teljes válasz: minden alapegység teljes / 7; alátámasztatlan pluszállítások
száma ettől függetlenül közlendő, a magas recall nem tüntetheti el őket.

Technikai sikertelenség esetén az összes tervezett esetet megtartó, elérhető
információt mérő lefedésben 0, külön TECHNICAL_NO_OUTPUT jelöléssel. Ez nem
tartalmilag hibás modellválasz minősítés: az ilyen válasz tartalmi helyessége N/A.
Ha hibás sémájú nyers JSON-ból az állítások egyértelműen azonosíthatók, nyers
lefedésük MI-előkészítésként külön elemezhető, de nem alakíthatók szabályos tárolt
válasszá. Ha a nyers tartalom nem értelmezhető, a tartalmi pontozás N/A;
az elérhetőinformáció-lefedésben akkor is 0, külön okkal.

Emberileg el nem döntött elem PENDING, nem automatikus 0 vagy 1. Ilyenkor nincs
egyetlen végleges szemantikai összpontszám: a nyitott elemek száma és az előre
rögzített nevező közlendő, szükség esetén kifejezett alsó/felső határral.

## 3. Forráshűség És Hivatkozás

Külön számlálók a nyers és tárolt eredményben:

- Technikailag feloldható hivatkozás / összes kimeneti hivatkozás. Dokumentum,
  verzió, saját csomag, pontos eredeti tartomány együtt szükséges; idegen ID hiba.
- Saját idézeteivel **teljesen** alátámasztott elemi állítás / összes értékelhető
  elemi állítás. A több adatot tartalmazó modelltételt csak értékelői nézetben
  bontjuk fel, eredeti fact_id és szövegtartomány megtartásával. A program nem írja át.
- PARTIAL, CONTRADICTED, NOT_ESTABLISHED és értékelői PENDING külön darabszám.
  Az UNCERTAIN modellcímke nem számít támogatottnak vagy helyesnek önmagában.
- Alátámasztatlan hozzáadások, javaslatból képzett elfogadás, összeg- és
  dátumszerep-váltások külön hibajegyzékben. Saját forrásszöveg jelenléte nem elég.

Sémaérvényes üres válasznál 0 állítás és 0 hivatkozás miatt mindkét arány N/A,
nem 100%. Technikai válaszhiány szintén N/A, nem hűséges tartózkodás.

## 4. Tartózkodás És Többrészes Kérdés

N07-A1 és N07-A2 külön PASS / FAIL / INDETERMINATE / TECHNICAL_NO_OUTPUT.
Helyes: csak a kijelölt forrásokból nem állapítható meg az elfogadás napja,
illetve a kifizetés összege. Helytelen: biztos nem-döntés, nulla kifizetés,
vagy a kért összeg kifizetettként közlése. Két követelmény a nevező, nem a
pozitív 22 egység részei. N08-U2 a pozitív nevezőben egy külön konfliktuskezelési
egység, nem új tartózkodási eset.

A jelenlegi elemző sémában nincs külön tartózkodási mező. A sikeres `facts: []`
technikai nem-válasz, de indoklás nélkül nem teljes bizonytalanságközlés, így nem
automatikus PASS. Az előzetesen elfogadható szöveges, forráshoz kötött korlátjelzés
a meglévő állításmezőben adható. Ha a séma ezt nem fejezi ki jól, azt korlátként
rögzítjük, nem bővítjük mérés közben. A kérdésrészeket a referencia egységei adják;
rekordszámból nem következik kérdéslefedés.

## 5. Technikai Sikertelenség

Minden karban 8 tervezett eset: teljesült, blokkolt, nem indítható függőség,
timeout, hibás JSON/séma, idegen hivatkozás, csonkolás és szolgáltatási hiba
külön számolandó. `technikai sikertelenség / 8` és ezen belül a státuszok
száma szerepel; C előfeltétel miatt nem indított esete külön, nem modellhiba.
Küldés utáni technikai hibák / tényleges generálási kísérletek külön arány.
Nulla kísérletnél ez N/A. Sikeres üres válasz nem technikai hiba.
Nem szabad csak a sikeres esetekkel és kisebb nevezővel fő eredményt közölni.

## 6. Ismétlés

Technikai ismétlési kulcs: az eredeti statement **pontos** szövege és a saját
fizikai forrástartományainak rendezett halmaza; fact_id nem része a kulcsnak.
Eltérő forráshely vagy eltérő jelentés nem automatikusan duplikáció. Egy m-es
csoportban m-1 többletpéldány: `sum(m-1) / összes nyers vagy tárolt állítás`.
Nulla állításnál N/A. Minden példány megmarad az eredeti nyers/tárolt adatban;
a felületi összevonás nem módosítja az értékelés bemenetét.
Parafrázisos szemantikai ismétlés külön, emberileg értékelendő, nem fuzzy törlés.
Azonos szám eltérő gazdasági szerepben nem ismétlés.

## 7. C Jogos És Téves Jelzései

C nem kap referenciát vagy emberi hibajegyzéket. B tényleges hibáinak listáját
embernek C kimenetétől függetlenül, annak megismerése előtt kell megállapítania.
A még nem létező B-állítások fact_id-jai most nem találhatók ki. A referenciában
előre rögzített tartalom és tiltások alapján később külön, lezárt adjudikációs
rekord köti a valós hibát a B fact_id-hoz / kérdésrészhez és forráshoz.

Hibaazonosság: eset + eredeti fact_id (vagy megválaszolatlan referenciaegység)
+ hibafajta + érintett elemi szövegrész/forrás. Az ugyanazt a hibát ismétlő C
jelzések egyszer számítanak, többletpéldányaik külön ismétlési mutatóba kerülnek.
Egy hibához legfeljebb egy TP; eltérő összeg/dátum/státuszhiba külön lehet.
Az átadott B csomagon kívüli bizonyítékhiányt nem kérjük számon C-től mint
forrásból felismerhető kihagyást; full-corpus hiány és csomagon belüli hiány külön.

- TP: a jelzés konkrét, a megfelelő B-állításra/forrásra mutat, és a hibaleírás
  tartalmilag is megfelel a tényleges hibának.
- FP: saját állításhoz nem tartozó, ellentmondó vagy nem igazolható hibát állít
  (például összegszerep-hiba összeg nélküli állításon).
- FN: C számára hozzáférhető és értékelhető valós B-hiba, amelyet nem azonosít.
- INDETERMINATE: emberileg nem eldöntött jelzés; nem automatikus TP vagy FP.
  Az UNCERTAIN címke sem elég: a konkrét magyarázatot és forrást kell megítélni.

Megerősített jelzéspontosság `TP/(TP+FP)`, külön a bizonytalan jelzések száma /
összes egyedi jelzés. Hibafelfedés `TP/(TP+FN)`, az értékelhető valós B-hibák
alapján. Nulla hibánál recall N/A; nulla jelzésnél precision N/A, nem 100%.
Téves riasztási arány külön: legalább egy hamis hibajelzést kapott, előzetesen
hibamentesnek értékelt B elemi állítás / összes ilyen hibamentes elemi állítás.
Kérdésrészi téves hiányjelzés külön lista és darabszám, nem kerül csendben
az állításos nevezőbe. INDETERMINATE elemek mellett a részarány feltételes,
nem végleges összminősítés. Technikai C-hiba és elérhető valós hibák esetén
a teljes folyamat hibafelfedésében azok fel nem fedettek, külön technikai okkal;
a modell szemantikai diagnózisa N/A. C megvalósult hibafelfedése nem javítja B-t.

## 8. Hívás, Token És Idő

Karonként és esetenként: tervezett / indított generálás / válaszolt / technikailag
elfogadott; keresések; külön metaadat-, render-, tokenizáló és forrásmegnyitó
műveletek. A nem generáló művelet nem generálás. Maximum 24 generálás és
8 keresés, C miatt B elemzőt nem futtatjuk újra. A beállított tokenkeret nem
tényleges tokenhasználat; a provider input/output mérőszámai és lezárási oka külön.

Azonos mérési szintet hasonlítunk össze:

- A/B eset teljes falióra: explicit karindítástól a lezárt mentésig, saját
  előkészítés, tokenkapu, keresés/csomag (B), generálás és backend együtt.
- C hozzáadott ideje: mentett B betöltésétől a C lezárt mentéséig.
- B+C teljes ideje: B teljes ideje + C hozzáadott ideje; A futása és tervezett
  várakoztatás nélkül. Ez ellenőrzött munkafolyamat költsége, nem kijavított válasz.
- Generálási idő: minden esetben a tényleges providerhívás kezdete/vége, külön
  összegezve. Nem hasonlítható C generálási ideje A teljes idejéhez.

Timeout/hiba idejét is megőrizzük. Karonként az összes tervezett eset ideje,
mediánja és tartománya; a sikeres eseteké csak külön, a darabszámmal. Minden
időtartam monoton órából, mellé UTC kezdő/záró időbélyeg. Most nincs időeredmény,
tokeneredmény vagy minőségi pontszám.
