# Neurion Gov – szakdolgozati kódkiadás

Ez a Pázmány ITK szakdolgozatában tárgyalt döntés-előkészítő prototípus külön forráskiadása, a `4b983865905e1ec9d4ea4781d3d72256dfed95db` fejlesztői változat alapján. Az M15 tíz kódhelyét az [M15_KODHELYEK.tsv](M15_KODHELYEK.tsv) sorolja fel. A fájlok eredetét és a csomagolási eltéréseket a [FORRASJEGYZEK.tsv](FORRASJEGYZEK.tsv) rögzíti. A csomag SQLite-alapbeállítást és szintetikus példát ad a helyi kipróbáláshoz. Nem tartalmazza a fejlesztői Git-előzményt vagy a bírálói bizonyítékokat.

## Helyi kipróbálás API-kulcs nélkül

A próba Python 3.11-gyel, a `.nvmrc` szerinti Node-verzióval és pnpm 11.7.0-val végezhető. A függőségek telepítése elérhető csomagregisztert igényelhet. A példa **Mock** szolgáltatót használ: nem igényel modellt, kulcsot, hivatali iratot vagy külső modellhívást. Ne válassz online vagy Ollama módot.

Első terminál, a kicsomagolt vagy klónozott tároló gyökeréből:

```sh
cd backend
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt -c requirements.lock.txt
set -a
. ../.env.example
set +a
unset OPENAI_API_KEY
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Második terminál, a tároló gyökeréből:

```sh
cd frontend
pnpm install --frozen-lockfile
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000 pnpm dev --hostname 127.0.0.1
```

Nyisd meg a [döntés-előkészítő felületet](http://127.0.0.1:3000/decision). Válaszd az [examples/minta.txt](examples/minta.txt) fájlt, kattints a **Feltöltés indítása**, majd a **Ténykinyerés indítása** gombra. A `mock` szolgáltató négy DRAFT tételt ad saját idézettel: a kitalált szervezetet, a **12 000 000 Ft tervezett költséget**, a **2027. január 31-i határidőt** és a felelős szervezeti egységet. A felhasznált részletek ellenőrizhetők a feltöltött szövegben. A Mock csak előre ismert mintaszövegeket ismer fel. Kimenete programozott demonstráció, nem új modellválasz, mérési eredmény vagy hivatalos döntés.

A háttérszolgáltatás állapota a [helyi health végponton](http://127.0.0.1:8000/health) ellenőrizhető. Leállítás: mindkét terminálban Ctrl+C. A csomag történeti kutatási prototípus, nem intézményi telepítésre készült.
