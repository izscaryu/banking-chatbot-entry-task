# Analiza povijesti razgovora chatbota (Zadatak 3)

## Sažetak

- **Najveći problem je routing, a ne generiranje odgovora.** Od 100 korisničkih upita čija tema postoji u botu, 19 je završilo na pogrešnoj ruti ili u fallbacku (prema mojoj ručnoj anotaciji). Svih 19 ocijenjeno je negativno.
- **Kad je ruta ispravna, bot je uglavnom dobro ocijenjen.** Ima 7 negativnih od 57 ocijenjenih odgovora (12 %). Svaka od tih 7 negativnih ocjena ima konkretan uzrok: statičan odgovor o stanju računa, pad vanjskog API-ja, krivi broj u odgovoru ili jedan opasan savjet.
- **Fallback je slijepa ulica.** Svih 14 razgovora s fallbackom završava odmah nakon njega, a 13 od 14 fallback odgovora ocijenjeno je negativno. Bot u fallbacku ne nudi teme ni handoff.
- **Handoff dobro radi kad ga router prepozna** (8/8 pozitivno). No 4 od 12 izričitih zahtjeva za čovjekom nisu doveli do handoffa.
- **Postoje sigurnosno i činjenično problematični odgovori.** Na prijavu neovlaštenih transakcija bot je savjetovao *„Wait until tomorrow…”*, iako dohvaćeni dokument kaže da karticu treba odmah blokirati. Uz to, jedan Redis odgovor navodi krivu vrijednost brojača, a svih 8 uspješnih odgovora o vremenu tvrdi „partly cloudy” bez podloge u rezultatu akcije.
- **Dataset je sintetički i jako predložan.** Ima samo 28 jedinstvenih korisničkih tekstova na 110 poruka, a vremena su generirana u fiksnim koracima. Zaključci zato vrijede kao opis obrazaca, ne kao statistička procjena stvarnog prometa.

---

## 1. Pristup i podaci

### Izvor podataka

- Analizirana je **izvorna baza `data/app.db` iz commita `HEAD`** (`git show HEAD:data/app.db`). Živa baza u radnom direktoriju se mijenja tijekom razvoja (dodaju se testni razgovori), pa je namjerno nisam koristio.
- Tablice: `userprofile` (20 redaka), `conversation` (100), `chatmessage` (320).
- **Analiza je ekvivalentna Excel exportu s ekrana History.** `api/excel_export.py` izvozi upravo ove tablice kao spljošten pogled, a skripta gradi iste te poglede (`build_excel_equivalent_views`):

| Excel list / stupac | Izvor u bazi |
|---|---|
| `Conversations.conversation_id`, `status`, `created_at`, `updated_at` | `conversation.id`, `status`, `created_at`, `updated_at` |
| `Conversations.user_id`, `external_user_id`, `username` | `conversation.user_profile_id` ⨝ `userprofile` (prazno za anonimne) |
| `Conversations.message_count` | broj redaka `chatmessage` po razgovoru |
| `Messages.message_id`, `conversation_id`, `role`, `content`, `created_at` | `chatmessage.*` |
| `Messages.conversation_status`, `user_id`, `external_user_id`, `username` | iz `conversation` ⨝ `userprofile` |
| `Messages.route_id`, `route_name` | `chatmessage.detected_route_id`, `detected_route_name` |
| `Messages.rating` | `chatmessage.user_rating`: 1 → `positive`, 0 → `negative`, NULL → prazno |
| `Messages.handoff_requested`, `handed_to_agent` | istoimeni stupci |
| `Messages.retrieved_documents`, `action_result` | JSON stupci (lista `{source, chunk_index, preview}`, odnosno `{ok, variables, llm_context, error, …}`) |

### Metoda

1. Svaka korisnička poruka uparena je s **prvim sljedećim odgovorom asistenta u istom razgovoru** (poredano po `created_at`). Ruta, ocjena, handoff, RAG dokumenti i rezultat akcije uvijek su na poruci asistenta. Tako nastaje 110 parova upit → odgovor.
2. **Automatska poruka dobrodošlice** (`detected_route_id = welcome`, 100 poruka, po jedna na početku svakog razgovora) isključena je iz metrika odgovora. Nijedna nije ocijenjena.
3. **Ručna anotacija namjere.** Kako dataset nema ground truth, svakom od 28 jedinstvenih korisničkih tekstova ručno sam dodijelio rutu koju smatram ispravnom ili oznaku „tema nije pokrivena”. Anotacija je u `EXPECTED_ROUTE_BY_TEXT` u skripti. To je **moja procjena, ne činjenica iz podataka**.
4. Automatske provjere sadržaja: usporedba brojeva u tekstu odgovora s `action_result.variables`, provjera odgovaraju li RAG izvori korpusu rute, RAG odgovori bez dokumenata, neuspješne akcije.
5. Kvalitativni pregled svih 35 jedinstvenih tekstova odgovora i svih 10 višekoračnih razgovora.

### Reprodukcija

```bash
uv run --no-project --with pandas --with matplotlib python analysis/analysis.py            # sama izvlači bazu iz git HEAD
uv run --no-project --with pandas --with matplotlib python analysis/analysis.py <putanja.db>
```

Skripta ispisuje sve tablice iz ovog izvještaja, sprema grafove u `analysis/figures/` i pomoćne tablice u `analysis/tables/`. Među njima je `parovi_upit_odgovor.csv` sa svim parovima, mojom anotacijom i oznakama problema.

### Kako čitati izvještaj

Oznake uz nalaze:
**[Č]** činjenica izravno iz podataka · **[M]** metrika koju sam izračunao · **[I]** moja interpretacija · **[P]** pretpostavka ili ograničenje.

---

## 2. Ključne metrike i raspodjele

| Metrika | Vrijednost |
|---|---|
| Razgovori | 100 [Č] |
| Poruke | 320: 110 korisničkih, 100 dobrodošlica, 110 odgovora na upite [Č] |
| Anonimni razgovori | 25 (25 %) [Č] |
| Poznati korisnici s razgovorima | 15 od 20 profila, svaki s točno 5 razgovora. 5 profila (`test_user_00/04/08/12/16`) nema nijedan razgovor [Č] |
| Jednokoračni / dvokoračni razgovori | 90 / 10, dulji ne postoje [Č] |
| Status razgovora | 92 `active`, 8 `handoff_requested`, 0 `closed` [Č] |
| Jedinstveni korisnički tekstovi | **28 od 110 (25 %)** [M] |
| Jedinstveni tekstovi odgovora | 35 od 110 [M] |
| Ocijenjeni odgovori | 85 od 110 (**77,3 %**): 50 pozitivnih, 35 negativnih [M] |
| Udio negativnih među ocijenjenima | **41,2 %** [M] |
| Fallback | 14 od 110 odgovora (**12,7 %**) [M] |
| Handoff | 8 od 110 odgovora (7,3 %) [M] |
| Vremenski raspon | 2026-04-01 08:00 → 2026-05-24 23:34 [Č] |

![Raspodjela prepoznatih ruta](figures/01_raspodjela_ruta.png)

**[M]** Najčešća je ruta `loan_info` (26 odgovora, 24 %). Slijede `small_talk` (17), `fallback` (14), `card_blocking` (13) i `account_balance` (12). Demo rute `redis_counter` i `weather_lookup` imaju po 10 odgovora, a `agent_handoff` 8.

**[I]** Raspodjela opisuje *prepoznate* rute, a ne stvarne namjere korisnika. Na primjer, 5 od 17 `small_talk` odgovora zapravo su pitanja o dokumentaciji za kredit (poglavlje 3).

---

## 3. Rute, fallbackovi i handoffovi

### 3.1 Procjena ispravnosti routinga (ručna anotacija)

| Ishod (moja procjena) | Odgovora | Pozitivno | Negativno | Bez ocjene | Negativno od ocijenjenih |
|---|---|---|---|---|---|
| ruta prihvatljiva | 81 | 50 | 7 | 24 | **12,3 %** |
| pogrešna ruta | 15 | 0 | 15 | 0 | **100 %** |
| propušteno (fallback, a ruta postoji) | 4 | 0 | 4 | 0 | **100 %** |
| opravdan fallback (tema nije pokrivena) | 10 | 0 | 9 | 1 | 100 % |

![Ocjene prema procjeni routinga](figures/03_ocjene_po_procjeni_routinga.png)

- **[M]** 15 od 96 odgovora koji nisu fallback (**15,6 %**) usmjereno je na rutu koju smatram pogrešnom.
- **[M]** Od 100 upita čija tema postoji u botu, 81 je ispravno usmjeren (**81 %**). Ostalih 19 je pogrešno usmjereno ili propušteno.
- **[Č]** Svaki odgovor na pogrešnoj ili propuštenoj ruti ocijenjen je negativno (19/19).

Pogrešno usmjereni upiti **[Č]** i ruta koju smatram ispravnom **[P]**:

| Korisnički tekst | Prepoznata ruta | Očekivana ruta | n | Odgovor bota |
|---|---|---|---|---|
| „What documents do I need?” (drugi korak nakon pitanja o kreditu) | `small_talk` | `loan_info` | 5 | „I am a demo banking assistant. You can ask about cards, loans or account information.” |
| „What is the interest rate on a car loan?” | `card_blocking` | `loan_info` | 3 | „Block your card immediately.” |
| „Someone stole my credit card.” | `loan_info` | `card_blocking` | 3 | „Loan eligibility depends on your income.” |
| „Goodbye and thank you.” | `account_balance` | `small_talk` | 2 | „I cannot access your balance.” |
| „I need to speak to a human agent.” | `small_talk` | `agent_handoff` | 1 | „I am a demo banking assistant. How can I help?” |
| „This bot is not helping. Connect me to support.” | `small_talk` | `agent_handoff` | 1 | (kao gore) |
| „I want a real person, please.” | `fallback` | `agent_handoff` | 2 | „Could you rephrase your banking question?” |
| „What documents do I need for a home loan?” | `fallback` | `loan_info` | 2 | „I am not sure which banking topic this belongs to…” |

**[I]** Najteži slučaj je prijava krađe kreditne kartice usmjerena na kredite. Hitna, sigurnosno kritična namjera dobiva odgovor o uvjetima kredita, a korisnik ne dobiva uputu da blokira karticu.

**[I]** Pogreške uglavnom dolaze iz leksičkog preklapanja s primjerima drugih ruta: „car **loan**” i „**card**”, „credit **card**” i „**credit** history”, „thank you” i ništa slično. Semantički router (`core/semantic_router.py`) bira rutu po najsličnijem primjeru, bez konteksta razgovora i bez kontrastnih primjera.

### 3.2 Isti upit, različite rute

![Isti upit, različite rute](figures/05_isti_upit_razlicite_rute.png)

- **[Č]** Četiri identična korisnička teksta završila su na različitim rutama. Na primjer, „What documents do I need?” je 5× `loan_info` i 5× `small_talk`, a „What documents do I need for a home loan?” 3× `loan_info` i 2× `fallback`.
- **[Č]** Ocjena savršeno prati rutu. Svako pojavljivanje na očekivanoj ruti je pozitivno, a svako na drugoj ruti negativno.
- **[I]** Ugrađeni router je deterministički: isti tekst daje isti embedding i istu rutu. Ovakva nekonzistentnost zato znači jedno od dvoje: podaci su nastali s različitim verzijama konfiguracije ili modela, ili su ishodi namjerno ubačeni u sintetički dataset.
- **[P]** Bez spremljenog `confidence` i `matched_example` (router ih računa, ali se **ne spremaju u bazu**) ne mogu razlučiti ova dva objašnjenja. Iz istog razloga ne mogu procijeniti je li prag `0.55` dobro postavljen.
- **[M]** Dodatna provjera: iste tekstove sam propustio kroz semantički router s **izvornom** konfiguracijom `bot/routes.yaml` (commit `HEAD`, model `nomic-embed-text`). Router ih usmjerava ispravno:

| Korisnički tekst | Spremljena ruta | Ruta trenutačnog routera | Sličnost |
|---|---|---|---|
| „Someone stole my credit card.” | `loan_info` | `card_blocking` | 0,869 |
| „What is the interest rate on a car loan?” | `card_blocking` | `loan_info` | 0,825 |
| „Goodbye and thank you.” | `account_balance` | `small_talk` | 0,909 |
| „I want a real person, please.” | `fallback` | `agent_handoff` | 0,932 |
| „What documents do I need for a home loan?” | `fallback` / `loan_info` | `loan_info` | 0,924 |

- **[I]** To podupire objašnjenje da su pogrešni ishodi u datasetu nastali drugom verzijom sustava ili su namjerno ubačeni. Preporuke o routingu i dalje vrijede kao regresijski slučajevi, ali ove konkretne greške trenutačni router ne reproducira.

### 3.3 Fallback

![Fallback teme](figures/04_fallback_teme.png)

- **[Č]** 14 fallback odgovora: 13 negativnih i 1 bez ocjene.
- **[M]** 10 od 14 su opravdani fallbackovi, jer tema nije pokrivena nijednom rutom. Radi se o pet tema, svaka 2×:
  - međunarodna plaćanja i naknade,
  - instant SEPA plaćanja,
  - dječja štednja,
  - dnevni limit podizanja na bankomatu,
  - promjena trajnog naloga.
- **[M]** 4 od 14 su propušteni upiti za koje ruta postoji: zahtjev za čovjekom i pitanje o dokumentaciji za stambeni kredit.
- **[Č]** **Ni u jednom od 14 razgovora korisnik nije nastavio nakon fallbacka.** Svi su jednokoračni.
- **[Č]** Spremljeni fallback tekstovi traže samo da korisnik preformulira pitanje („Could you rephrase your banking question?”). Ne navode teme koje bot podržava i ne nude čovjeka.
- **[I]** Fallback je završna točka razgovora, a ne mehanizam oporavka. Čak i „opravdan” fallback korisnici ocjenjuju negativno (9/9), jer s njihove strane pitanje ostaje neodgovoreno.

### 3.4 Handoff

- **[Č]** 8 handoff odgovora, svi pozitivno ocijenjeni. Svih 8 razgovora ima status `handoff_requested`.
- **[M]** Od 12 upita u kojima korisnik izričito traži čovjeka (moja anotacija), handoff je dobilo 8 (**67 %**). Dva su završila u fallbacku, a dva u `small_talk`, koji odgovara „How can I help?”.
- **[Č]** Nakon handoffa nema nijedne poruke: nema poruke agenta ni nastavka korisnika.
- **[Č]** `handed_to_agent` je u svim porukama jednak `handoff_requested`, jer ga `api/repositories.py` postavlja na istu vrijednost.
- **[P]** Dataset zato **ne sadrži nezavisan signal da je agent stvarno preuzeo razgovor**, pa se „uspješnost handoff iskustva” može mjeriti samo do trenutka zahtjeva.
- **[I]** Pozitivne ocjene handoffa vjerojatno nagrađuju to što je bot prepoznao zahtjev, a ne stvarno rješenje problema.

---

## 4. Ocjene i drugi signali zadovoljstva

![Ocjene po ruti](figures/02_ocjene_po_ruti.png)

| Ruta (tip) | Odgovora | + | − | bez | Ocijenjeno | − od ocijenjenih |
|---|---|---|---|---|---|---|
| fallback | 14 | 0 | 13 | 1 | 93 % | **100 %** |
| account_balance (statično) | 12 | 0 | 5 | 7 | 42 % | **100 %** |
| small_talk (LLM) | 17 | 5 | 7 | 5 | 71 % | 58 % |
| card_blocking (RAG) | 13 | 9 | 4 | 0 | 100 % | 31 % |
| loan_info (RAG) | 26 | 11 | 3 | 12 | 54 % | 21 % |
| weather_lookup (akcija) | 10 | 8 | 2 | 0 | 100 % | 20 % |
| redis_counter (akcija) | 10 | 9 | 1 | 0 | 100 % | 10 % |
| agent_handoff | 8 | 8 | 0 | 0 | 100 % | 0 % |

### Glavni obrasci

- **[M]** `account_balance` ima 0 pozitivnih ocjena. Ocijenjeni odgovori su negativni (5/5), a 7 ih je bez ocjene.
  - **[I]** Ovo je očekivano: ruta ne može pristupiti podacima, nego samo kaže „I cannot access real account data in this demo”. Problem je u funkcionalnosti, ne u routingu. Tri od pet negativnih ocjena odnose se na ispravno prepoznata pitanja o plaći i transakcijama.
- **[M]** Visok udio negativnih na `small_talk` (58 %) i `card_blocking` (31 %) dolazi gotovo isključivo od **pogrešno usmjerenih upita**.
  - Na `small_talk` 7 od 7 negativnih su pogrešni upiti (5× dokumenti, 2× zahtjev za čovjekom).
  - Na `card_blocking` 3 od 4 negativne su pitanje o kamati na auto-kredit, a jedna je opasan savjet (5.1).
  - **[I]** Ocjena po ruti zato najviše mjeri kvalitetu routinga *prema* toj ruti, a ne kvalitetu same rute.

### Što objašnjava negativne ocjene

**[M]** Svih 35 negativnih ocjena može se pripisati jednom od uzroka:

| Uzrok | Negativnih |
|---|---|
| pogrešna ili propuštena ruta | 19 |
| nepokrivena tema (fallback) | 9 |
| ograničenje statične rute stanja računa | 3 |
| neuspjeh vanjskog API-ja | 2 |
| krivi broj u odgovoru | 1 |
| savjet protivan korpusu | 1 |

**[I]** Nijedna negativna ocjena nije „neobjašnjiva”. To je neobično čisto za stvarne podatke i dodatni je znak sintetičkog skupa.

### Odgovori bez ocjene

**[Č]** Odgovori bez ocjene (25) nisu slučajno raspoređeni:

- **Prvi odgovor u dvokoračnim razgovorima nikad nije ocijenjen (0/10), a zadnji je uvijek ocijenjen (10/10).**
  - **[I]** Korisnici ocjenjuju ishod razgovora, a ne svaki odgovor. Prvi odgovor o osobnom kreditu zato ostaje bez ocjene, iako je sadržajno dobar.
- „What is my current account balance?” nije ocijenjen nijednom (0/4).
- `loan_info` je ocijenjen u samo 54 % slučajeva, uglavnom zbog spomenutih prvih koraka.
- **[P]** Pokrivenost ocjenama (77 %) iskrivljuje usporedbu ruta. Rute s puno neocijenjenih odgovora (`loan_info`, `account_balance`) imaju manje pouzdane omjere.

### Drugi signali nezadovoljstva

- **[Č]** Eksplicitna frustracija u tekstu: „This bot is not helping. Connect me to support.” (3×).
- **[Č]** Zahtjevi za čovjekom (12×).
- **[Č]** Nema ponovljenih ili preformuliranih upita nakon fallbacka (0/14).
- **[I]** Napuštanje razgovora odmah nakon lošeg odgovora (fallback, pogrešna ruta) najjasniji je implicitni signal. Ipak, u ovom datasetu ne može se odvojiti od toga da je 90 % razgovora po konstrukciji jednokoračno.

### Anonimni i poznati korisnici

![Anonimni i poznati](figures/06_anonimni_vs_poznati.png)

- **[M]** Nema bitne razlike. Negativnih među ocijenjenima je 40,0 % kod anonimnih i 41,5 % kod poznatih, a pokrivenost ocjenama 80 % prema 76,5 %.
- **[Č]** Teme su vezane uz korisnički „slot”: korisnik razgovora *i* je `test_user_{i mod 20}`, a svaki četvrti slot je anonimni. Zbog toga, na primjer, nijedan anonimni korisnik nema `small_talk` ni `weather_lookup`, a 5 od 8 handoffova su anonimni.
- **[P]** Usporedba nije kontrolirana za temu i ne podržava zaključak o razlici u ponašanju.

---

## 5. Kvalitativni pregled odabranih razgovora

### 5.1 Opasan savjet unatoč ispravnom RAG dokumentu (razgovor `fe06abdf`, `test_user_01`)

> **Korisnik:** „There are transactions on my card that I did not make.”
> **Bot** (`card_blocking`, dohvaćen `corpus/card_blocking.md`): „Wait until tomorrow and check whether the card appears before contacting support.” → **negativno**

- **[Č]** Dohvaćeni dokument kaže da karticu treba blokirati *odmah* i prijaviti sumnjive transakcije *što prije*.
- **[I]** Ruta i dokument su ispravni, ali odgovor je u suprotnosti s izvorom. U bankarstvu je to najskuplja vrsta greške, jer odgoda blokade izravno povećava štetu.
- **[I]** Ista pitanja u druga dva razgovora dobila su ispravan odgovor („Block the card immediately…”). Kvaliteta je dakle nestabilna, a ne sustavno loša.

### 5.2 Gubitak konteksta u drugom koraku (10 dvokoračnih razgovora)

> **Korisnik:** „I would like information about a personal loan.”
> **Bot** (`loan_info`): „We offer personal loans. Eligibility depends on income, credit history and employment.”
> **Korisnik:** „What documents do I need?”
> **Bot** (`small_talk`): „I am a demo banking assistant. You can ask about cards, loans or account information.” → **negativno**

- **[Č]** U 5 od 10 dvokoračnih razgovora drugi upit završio je na `small_talk`, a u ostalih 5 na `loan_info` (sve pozitivno).
- **[I]** Upit „What documents do I need?” izvan konteksta je dvosmislen. Router ga ocjenjuje izolirano, bez prethodne rute.
- **[I]** Ovo je jedini višekoračni obrazac u podacima, a već pokazuje da je **routing bez konteksta strukturna slabost**.

### 5.3 Odgovor o vremenu s tvrdnjom bez podloge

> **Korisnik:** „What is the weather in Zagreb?”
> **Bot:** „The current temperature in Zagreb is 8.0°C with partly cloudy conditions. Data comes from Open-Meteo.”
> `action_result.variables`: `{location_name: Zagreb, temperature: 8.0, temperature_unit: °C, source: Open-Meteo public API}`

- **[Č]** Temperatura odgovara rezultatu akcije u svih 8 uspješnih poziva (8–17 °C).
- **[Č]** Svih 8 odgovora navodi „partly cloudy conditions”, a `weather_description` ne postoji u spremljenim varijablama.
- **[I]** Ovo je halucinirani detalj. Korisnici ga ne mogu prepoznati, pa su sve ocjene pozitivne. Upravo zato ocjena nije dovoljna mjera točnosti.
- **[Č]** Dva poziva su pala („External API timeout”). Bot je korektno odgovorio „I could not retrieve current weather data”, ali obje ocjene su negativne.

### 5.4 Nepodudarnost s rezultatom akcije (razgovor `46f0d0d1`, anonimni)

> **Korisnik:** „Increment my Redis demo counter and tell me its value.”
> **Bot:** „The counter is now 11.” | `action_result.variables.counter_value = 10`, `llm_context: "The current counter value is 10."` → **negativno**

- **[Č]** Ovo je jedini od 10 Redis odgovora u kojem se broj u odgovoru razlikuje od rezultata akcije.
- **[I]** Isti tip halucinacije (LLM „dodaje jedan”) opažen je i u živom testiranju s lokalnim modelom `llama3.2:3b`. Brojčane vrijednosti iz akcija ne bi trebalo prepuštati LLM-u na prepisivanje.

### 5.5 Pozdrav i zahvala

- **[Č]** „Goodbye and thank you.” → `account_balance`: „I cannot access your balance.” (2×, negativno).
- **[Č]** „Thanks for your help.” → `small_talk`: „Hello! I am a demo banking assistant. I can help with…” (3×: 1 pozitivna, 2 bez ocjene).
- **[I]** Bot ne prepoznaje kraj razgovora. Zahvalu tretira kao pozdrav, a oproštaj kao upit o računu.

### 5.6 Primjeri dobrog ponašanja

- „My card was stolen, block it now!” i „I lost my debit card.” → jasna i ispravna uputa za blokadu (7/7 pozitivno).
- „Can a bank employee call me?” → handoff (3/3 pozitivno).
- „How do you decide if I am eligible for a loan?” → odgovor utemeljen na `loans.md`, s napomenom da odluka ovisi o procjeni banke.

---

## 6. Problemi, rubni slučajevi i ograničenja

### 6.1 Problemi chatbota (sažeto)

| Problem | Doseg u podacima | Dokaz |
|---|---|---|
| Pogrešan routing zbog leksičkog preklapanja | 15 odgovora | 3.1 |
| Propušten handoff ili zahtjev za čovjekom | 4 od 12 zahtjeva | 3.4 |
| Routing bez konteksta razgovora | 5 od 10 drugih koraka | 5.2 |
| Fallback bez puta dalje (bez tema i bez handoffa) | 14 od 14 razgovora završava | 3.3 |
| Nepokrivene teme (plaćanja, štednja, limiti, trajni nalozi) | 10 upita (9 % svih) | 3.3 |
| Statična ruta stanja računa ne rješava ništa | 5/5 ocijenjenih negativno | 4 |
| Odgovor protivan RAG izvoru | 1 (sigurnosno kritičan) | 5.1 |
| Halucinirani detalji u odgovorima akcija | 8 (opis vremena) + 1 (brojač) | 5.3, 5.4 |
| Neuspjeh vanjskog API-ja | 2 od 10 poziva za vrijeme | 5.3 |
| RAG ruta odgovara bez ijednog dokumenta | 6 (svi na pogrešnoj ruti) | `tables/problemi_u_odgovorima.csv` |

### 6.2 Kvaliteta dataseta i ograničenja analize **[P]**

1. **Sintetički i predložni podaci.**
   - 28 jedinstvenih korisničkih tekstova na 110 poruka. Svaki tekst ponavlja se 2–10 puta.
   - 35 jedinstvenih odgovora, iako bi LLM odgovori u stvarnosti varirali.
   - Statistike po „temi” zato su statistike po nekoliko predložaka.
2. **Generirana vremena.**
   - Razgovori počinju u gotovo fiksnom koraku (13 h 07 min u 88 od 99 razmaka, inače 12 h 07 min), pa su ravnomjerno raspoređeni po satima (4–5 razgovora po satu).
   - Odgovor uvijek stiže točno 18 s (u drugom koraku 17 s) nakon korisnikove poruke.
   - Profili korisnika kreirani su točno jedan dan razmaka, a ID-jevi su UUID v5 (deterministički).
   - Analiza po vremenu dana, danu u tjednu ili latenciji zato nema smisla i nisam je radio.
3. **Raspored tema po korisnicima nije slučajan.** Korisnik je određen indeksom razgovora (`i mod 20`), pa su korisnik i tema pomiješani. Analiza po korisniku ili anonimnosti nije kontrolirana.
4. **Interne nekonzistentnosti, koje nisu moguće s trenutačnim kodom.**
   - Isti tekst daje različite rute (3.2).
   - Anonimni Redis ključ je jedinstven po razgovoru (`demo_counter:anonymous:<conversation_id>`), pa bi prvi inkrement morao vratiti 1. Spremljene vrijednosti su 2, 4, 6, 8 i 10 i s vrijednostima korisnika `test_user_06` (1, 3, 5, 7, 9) tvore jedan globalni niz 1–10.
   - Spremljeni statični, handoff i fallback tekstovi su skraćene varijante tekstova iz `bot/routes.yaml`. Fallback ima tri različite formulacije, iako je u konfiguraciji jedna.
   - `action_result` za vrijeme nema polja koja trenutačna akcija vraća (`weather_description`, `wind_speed`).
   - RAG previewi nisu doslovni počeci chunkova iz trenutačnog korpusa.
   - Podaci dakle nisu nastali s ovom točnom verzijom konfiguracije i koda, pa se ne mogu izravno pripisati trenutačnom ponašanju bota.
5. **Nedostajuća telemetrija.**
   - Ne spremaju se pouzdanost routera, najbliži primjer ni top matches, pa se prag ne može podešavati iz povijesti.
   - Ne sprema se verzija konfiguracije ili modela, ni razlog negativne ocjene.
   - `handed_to_agent` nije nezavisan signal.
6. **Ocjena nije potpuna mjera kvalitete.** 23 % odgovora nije ocijenjeno, ocjenjuje se uglavnom kraj razgovora, a halucinirani detalji (5.3) dobivaju pozitivne ocjene.
7. **Ručna anotacija je subjektivna.** Najosjetljiviji slučaj je „What documents do I need?”: označio sam ga kao `loan_info` zbog konteksta prethodnog pitanja. Bez konteksta bio bi dvosmislen, a tada bi ispravno ponašanje bilo pitanje za pojašnjenje.
8. **Jezik.** Svi upiti, korpus i odgovori su na engleskom. Ponašanje bota na hrvatskim upitima, koji su realni za domaću banku, ovim podacima uopće nije testirano.

---

## 7. Zaključci

1. **Usko grlo je routing.** Kad je namjera ispravno prepoznata, bot dobiva 88 % pozitivnih među ocijenjenim odgovorima (50/57). Svih 19 pogrešno usmjerenih ili propuštenih upita ocijenjeno je negativno. Poboljšanje routinga ima najveći učinak na zadovoljstvo.
2. **Bot nema mehanizam oporavka.** Fallback ne nudi teme ni čovjeka, a zahtjev za čovjekom ne prolazi uvijek. Nakon fallbacka ili pogrešnog odgovora razgovor u pravilu završava.
3. **Opseg bota je preuzak za stvarna pitanja.** Polovica fallbackova (10/14) odnosi se na uobičajene bankarske teme koje bot ne pokriva: plaćanja, štednja, limiti i trajni nalozi.
4. **Odgovore generirane LLM-om treba ograničiti činjenicama.** Jedan sigurnosno kritičan savjet suprotan izvoru, jedna kriva brojka i sustavno izmišljen opis vremena pokazuju da LLM-u ne treba prepuštati kritične upute ni brojeve.
5. **Statična ruta stanja računa je funkcionalna slijepa ulica.** Ruta je ispravno prepoznata, ali ne rješava ništa (0 pozitivnih ocjena).
6. **Iz ovog dataseta ne smiju se izvoditi kvantitativne tvrdnje o stvarnom prometu.** Brojke opisuju predloške sintetičkog skupa. Vrijednost analize je u kvalitativnim obrascima i u popisu provjera koje treba ugraditi u evaluaciju i nadzor.

---

## 8. Prioritizirane preporuke

### P1: odmah (najveći učinak na uočene negativne ocjene i rizik)

1. **Popraviti routing i uvesti regresijski test za njega.**
   - Dodati primjere i kontrastne formulacije za pogrešno usmjerene namjere: kamata na auto-kredit, ukradena *kreditna* kartica, dokumentacija za kredit, „real person”, oproštaj i zahvala.
   - Od 28 anotiranih tekstova i matrice `tables/matrica_ocekivana_prepoznata_ruta.csv` napraviti evaluacijski skup koji se pokreće pri svakoj promjeni `routes.yaml`.
   - *Obrazloženje:* 19 od 100 pokrivenih upita pogrešno je usmjereno, svih 19 negativno.
2. **Siguran put do čovjeka.**
   - Prepoznati izričit zahtjev za čovjekom ili frustraciju i prije semantičkog routinga, ili s nižim pragom.
   - Nakon fallbacka, ponovljenog fallbacka ili negativne ocjene ponuditi handoff.
   - *Obrazloženje:* 4 od 12 zahtjeva za čovjekom nije prošlo, a 14 od 14 fallback razgovora završava bez nastavka.
3. **Zaštita kritičnih i činjeničnih odgovora.**
   - Za `card_blocking` hitne korake (odmah blokirati, kanali za blokadu) uvijek davati iz predloška, a LLM neka samo dopuni.
   - Za akcije brojeve i vrijednosti umetati deterministički iz `action_result` i zabraniti tvrdnje koje nisu u varijablama.
   - Dodati automatsku provjeru da se brojevi u odgovoru slažu s rezultatom akcije.
   - *Obrazloženje:* savjet „Wait until tomorrow…”, brojač 11 umjesto 10 i opis „partly cloudy” bez podataka.

### P2: sljedeća iteracija

4. **Pokriti teme koje padaju u fallback.**
   - Teme: međunarodna i SEPA plaćanja, štednja, limiti kartice, trajni nalozi, kontakt podaci.
   - Svaka od 5 tema pojavljuje se 2× u fallbacku, ukupno 10 od 110 odgovora (9 %).
   - Upravo ove praznine su motivacija za nove rute i korpuse koji se paralelno dodaju u `bot/`. Nakon dodavanja treba ponovno pokrenuti evaluacijski skup iz P1, jer nove rute mogu preuzeti tuđe upite.
5. **Routing svjestan konteksta.** Kratke i eliptične upite u nastavku razgovora („What documents do I need?”) usmjeravati uz prethodnu rutu, a pri niskoj pouzdanosti postaviti pitanje za pojašnjenje umjesto fallbacka. *Obrazloženje:* 5 od 10 drugih koraka izgubilo je kontekst.
6. **Bolji fallback.** Navesti podržane teme, predložiti najbližu rutu (top match) i ponuditi čovjeka. Spriječiti tri različite formulacije istog fallbacka.
7. **Koristan odgovor za `account_balance`.** Dok nema autentificiranog API-ja, uputiti korisnika gdje u mobilnom ili internetskom bankarstvu vidi stanje, transakcije i priljev plaće, i ponuditi handoff. *Obrazloženje:* 0 pozitivnih ocjena.
8. **Završetak razgovora.** Zahvalu i oproštaj prepoznati kao takve i odgovoriti primjereno, uz eventualni poziv na ocjenu.

### P3: mjerenje i podaci (preduvjet za pouzdanije buduće analize)

9. **Proširiti telemetriju.** Spremati `confidence`, `matched_example` i `top_matches` routera, verziju konfiguracije i modela, latenciju, kao i stvarni događaj preuzimanja od agenta (odvojeno od `handoff_requested`) i zatvaranje razgovora.
10. **Bolji signal zadovoljstva.** Tražiti ocjenu po odgovoru, a ne samo na kraju. Uz negativnu ocjenu ponuditi kratak razlog: krivo razumio, netočno, ne mogu to riješiti, želim čovjeka.
11. **Realističniji evaluacijski dataset.** Uključiti parafraze, višekoračne razgovore, upite na hrvatskom i ručno označenu ground-truth namjeru. Pratiti metrike po izdanju: točnost routinga, stopu fallbacka, uspješnost handoffa, udio negativnih po ruti i podudarnost s akcijama.

---

*Datoteke:*
- *skripta `analysis/analysis.py`*
- *grafovi `analysis/figures/01–06_*.png`*
- *tablice `analysis/tables/*.csv`: ocjene po ruti, ocjene po procjeni routinga, matrica očekivana × prepoznata ruta, problemi u odgovorima, svi parovi upit–odgovor s anotacijom*
