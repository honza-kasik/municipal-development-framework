# Municipal Development Framework

[![CI](https://github.com/honza-kasik/municipal-development-framework/actions/workflows/ci.yml/badge.svg)](https://github.com/honza-kasik/municipal-development-framework/actions/workflows/ci.yml)

[English README](../README.md)

**Analýza rozvoje měst a obcí by měla být dostupná každému.**

Municipal Development Framework je otevřený analytický framework pro česká města a obce, navržený primárně pro práci s AI agenty.

Podívejte se na ukázkovou publikovanou analýzu: [Litovel 2040](https://litovle.cz/vyhled-2040/) (externí ukázka). Ukázka zobrazuje data v rané fázi publikace; její vzhled a prezentace se dále vyvíjejí a mohou se změnit.

Umožňuje občanům, zastupitelům, novinářům, výzkumníkům i samosprávám vytvářet vlastní analýzy založené na veřejných datech, transparentní metodice a reprodukovatelných výpočtech.

Položte otázku o obci v přirozeném jazyce a nechte framework získat, ověřit a analyzovat potřebná data.

## Proč projekt vznikl

Porozumění rozvoji měst a obcí by nemělo být podmíněno přístupem k proprietárním analytickým platformám nebo nákladným poradenským službám.

Veřejná data mají umožňovat veřejnou kontrolu. Analytické výsledky mají být nezávisle ověřitelné, metodické předpoklady transparentní a alternativní scénáře rozvoje dostupné každému.

Municipal Development Framework se toho snaží dosáhnout kombinací:

- Otevřeného zdrojového kódu.
- Otevřené a zdokumentované metodiky.
- Automatizovaného získávání veřejných dat.
- Deterministických a reprodukovatelných výpočtů.
- Analýzy a interpretace s využitím umělé inteligence.
- Nezávislosti na konkrétním poskytovateli AI.

Framework poskytuje autonomní postupy pro demografii, obecní finance, RUD, bydlení, podmíněné fiskální a bytové scénáře, stávající územní strukturu a mezidoménové skládání analýz.

Samotný framework je bezplatný a má otevřený zdrojový kód. Použití externího AI agenta může vyžadovat samostatné předplatné nebo být zpoplatněno podle využití.

## Začněte otázkou

Naklonujte tento repozitář a v jeho adresáři spusťte Codex nebo Claude Code. Poté zadejte například:

> Analyzuj vývoj obyvatelstva Telče a vytvoř projekci do roku 2040. Vysvětli výsledky, dolož zdroje a popiš předpoklady.

Agent by měl samostatně získat a ověřit potřebná veřejná data, provést analýzu, zkontrolovat podklady a předložit interpretaci s odkazy na zdroje.

Autonomní demografická analýza nevyžaduje ruční přípravu profilu obce, datových souborů ani parametrů projekce.

Metodické instrukce pro AI agenty lze také [nainstalovat do jiného projektu](skills.md).

## Co framework umožňuje

| Úloha | Nástroj | Výsledek |
| --- | --- | --- |
| Analyzovat obec podle názvu nebo kódu | `municipal-framework demography` | Vyhledání oficiálních zdrojů, analýza demografického vývoje, volitelné projekce a dohledatelné podklady |
| Analyzovat hospodaření obce podle názvu nebo kódu | `municipal-framework finance` | Ověření obce a účetní jednotky MONITOR, historické příjmy, výdaje, dluh, investiční ukazatele a popisné srovnání s vybranými obcemi s dohledatelnými podklady a validací |
| Vypočítat podíl obce na rozpočtovém určení daní (RUD) | `municipal-framework rud` | Verzované legislativní parametry, ověření proti zveřejněným podílům vyhlášky, zákonné podíly, modelový výnos ze statutárních hrubých výnosů a pozorovaný výnos a marginální efekt změny obyvatel |
| Posoudit podmíněné fiskální důsledky demografických scénářů | `municipal-framework fiscal` | Využití ověřených vstupních běhů, plný přepočet RUD podílu pro každou projektovanou populaci, baseline s konstantní populací, roční a kumulativní rozdíly a oddělené demografické, legislativní a makroekonomické citlivosti |
| Analyzovat historickou bytovou výstavbu a bydlení | `municipal-framework housing` | Bytová výstavba MOS/BVZ, sčítání 2021 a SLDB 2011, domácnosti, stáří domů, technická vybavenost, harmonizovaná historická srovnání a normalizované srovnání s obcemi |
| Modelovat podmíněnou potřebu bydlení a rozvojové scénáře | `municipal-framework housing-demand` | Podmíněné scénáře domácností a obydlených bytů, požadavky na výstavbu, náhrady/aktivace, migrační kapacitní diagnostika, populační cíle a citlivosti z ověřených demografických a bytových běhů |
| Analyzovat stávající územní a sídelní strukturu obce | `municipal-framework spatial` | Autonomní získání RÚIAN, katastru, VFR a ÚHDP; území, katastrální území, ZSJ/části obce, parcely, registrované druhy pozemků, atributy a stopy staveb, objektivní hustota bydlení, validované GeoParquet/GeoJSON vrstvy, podklady, validace a česká zpráva |
| Analyzovat rezidenční rozvojovou kapacitu a srovnání s poptávkou | `municipal-framework spatial-capacity` | Klasifikace příležitostí pouze z účinných plánů se zachováním deklarované/upstream způsobilosti a konfliktů, plošně specifické pokrytí a podmíněnost, jedinečné přidělení budov a překryvů, práce s použitelnými omezeními, explicitní tok zásoby s mezemi při částečné evidenci, pokrytí příležitostí, ověřené podmínky oddělené od připravenosti, časově sladěné srovnání s potřebou bydlení v bytových jednotkách s lineárním plněním a oddělenými hrubými/čistými/ztrátovými pojmy, GeoParquet/GeoJSON, podklady, validace a česká zpráva |
| Analyzovat územní plány a prostorová rozvojová omezení | `municipal-framework spatial-planning` (aliasy `spatial-plans`, `spatial-constraints`) | Metadata NGÚP s řešením rozporů a překonaných verzí, dokumentované místní adaptéry plánů, regulací a omezení, oficiální záplavové a vodní vrstvy VÚV, BPEJ podle tříd ochrany RÚIAN k rozhodnému datu, vrstvy ochrany přírody AOPK a lesní pozemky z fáze 8A, uzavřená politika pokrytí omezení a průniky podle deskriptorů s rozpouštěným kombinovaným pokrytím, GeoParquet/GeoJSON, validace, podklady a česká zpráva |
| Složit mezidoménovou analýzu obce | `municipal-framework compose` (alias `cross-domain`) | Libovolný výběr nebo všech devět domén (demografie, finance, RUD, bydlení, fiskální a bytové scénáře, prostorová struktura, územní plány a kapacita; kontrakt `2.1.0`) s automatickým doplněním a využitím závislostí, přenosem prostorových voleb a přesných inventářů lokálních adaptérů, validací spotřebních kontraktů závislostí, mezidoménovými kontrolami konzistence, uzavřeným gateováním spotřebních hodnot a srovnání podle efektivního horizontu, zachováním geoprostorových artefaktů, konsolidovanými podklady a řetězci zdrojů, provázáním scénářů s ID podkladů a českou zprávou |
| Reprodukovat existující analýzu | `municipal-framework analyse` | Analýza z ověřených vstupů, srovnání obcí a podmíněné populační projekce |
| Připravit analýzu k připomínkám | `municipal-framework compose ...` + `publish-composition` (nebo `publish` pro připravený profil; `publish-demography` je zastaralá kompatibilní cesta pro starší běhy) | Lokální statický web k připomínkám s přehledným responzivním českým rozvržením, grafy a daty scénářů oříznutými na efektivní horizont, přesnými tabulkovými alternativami bez JavaScriptu, ověřeným katalogem scénářů a slovníkem pojmů, tiskovou verzí, ověřenými mapami, registry tvrzení/důkazů a práv distribuce, podklady ke stažení a samostatnou interpretací AI |
| Prověřit zdrojové dokumenty | `municipal-framework audit-extract` nebo `audit-compare` | Extrahovaná tvrzení nebo shody textových pasáží s odkazy na jejich umístění v dokumentech |
| Připravit širší analýzu rozvoje obce nebo strategii | Python moduly a metodické instrukce pro agenty | Výpočty v oblastech bydlení, veřejných financí a územních kapacit, kontrola strategií a jejich implementace |

Demografie je první plně autonomní analytickou oblastí. Revizi strategií a dokumentů lze provádět samostatně. Širší analýzy rozvoje obcí zatím vyžadují přípravu specifických podkladů.

## Principy frameworku

- **Primárně pro AI agenty:** uživatel formuluje otázky namísto ručního sestavování analytických postupů.
- **Deterministické výpočty:** kvantitativní výsledky vznikají pomocí testovatelného programového kódu, nikoliv generováním jazykovým modelem.
- **Analýza podložená daty:** zdroje, předpoklady, omezení dat a metodická rizika jsou výslovně dokumentovány.
- **Reprodukovatelnost:** kontrolní součty vstupů, ukládání zdrojových dat a možnost opakování výpočtů bez připojení k internetu umožňují nezávislé ověření výsledků.
- **Interpretace s využitím AI:** agent vysvětluje výsledky a hodnotí podklady, ale nenahrazuje deterministické výpočty.
- **Lidská kontrola:** výpočty, interpretace a schválení zveřejnění jsou samostatné kroky.
- **Nezávislost na poskytovateli AI:** analytické jádro lze používat bez AI agenta nebo konkrétního jazykového modelu.

## Použití z příkazové řádky

Framework lze používat také přímo, bez AI agenta.

Vyžaduje Python 3.12–3.14. Následující příkazy nainstalují framework do virtuálního prostředí v systémech macOS nebo Linux. Spusťte je z adresáře naklonovaného repozitáře.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install .

# Vytvoření samostatného pracovního adresáře obce.
mkdir -p ~/municipal-analysis/telc
cd ~/municipal-analysis/telc

municipal-framework demography Telč --to 2040 --out runs/telc
municipal-framework compose Telč --domains demography --to 2040 --runs-root runs --out runs/composition-telc
municipal-framework publish-composition runs/composition-telc --out site/telc

# Nebo publikujte validovaný cross-domain composition běh.
municipal-framework compose Telč --domains all --to 2040 --out runs/composition
municipal-framework publish-composition runs/composition --out site/composition
```

Otevřete `site/telc/index.html` pro lokální web v češtině. Generování webu
nevyžaduje připravený profil ani přístup k síti. Agent může zahrnout i svou samostatnou
interpretaci; viz [postup publikace](workflow.md#build-a-site-from-autonomous-demography).
Veřejné vydání nadále vyžaduje lidské schválení.

Volitelné závislosti:

| Rozšíření | Účel |
| --- | --- |
| `".[audit]"` | Extrakce textu z PDF |
| `".[economy]"` | Podpora starších formátů Excelu |
| `".[spatial]"` | Nástroje pro analýzu prostorových dat a příkaz `spatial` |

Rozšíření lze nainstalovat stejným příkazem `python -m pip install`. Základní instalace zahrnuje demografickou analýzu a generátor lokálního webu pro podporované výstupy.

Analýzy spouštějte z pracovního adresáře obce, aby zdrojová data a výsledky zůstaly mimo repozitář frameworku.

Framework zaznamenává stav zpracování a uchovává stažená data v lokální cache indexované podle kontrolních součtů. Při prvním spuštění může objem stažených dat dosahovat několika gigabajtů. Uložené podklady lze využívat při dalších analýzách.

Další možnosti:

- `--from 2016` – omezení historického období.
- `--offline` – opakování analýzy z ověřených lokálně uložených dat.
- `--backtest` – retrospektivní ověření populačních projekcí na historických datech.

Pro přesnou reprodukci existující analýzy použijte [průvodce pracovním postupem](workflow.md).

## Dokumentace

- [Autonomní demografie](autonomous-demography.md) – průběh autonomní analýzy, validace a zbývající omezení.
- [Autonomní obecní finance](autonomous-finance.md) – průběh analýzy hospodaření obce nad daty MONITOR, validace a zbývající omezení.
- [Autonomní RUD](autonomous-rud.md) – verzované legislativní parametry, zákonné podíly, modelový výnos ze statutárních hrubých výnosů versus pozorovaný výnos, ověření vymezení daňového základu, marginální efekty a validace.
- [Autonomní historické bydlení](autonomous-housing.md) – bytová výstavba, sčítací údaje 2021 a SLDB 2011 o bydlení a domech, oficiální dokončené byty 2025, historická srovnání, normalizované srovnání s obcemi a validační záruky.
- [Autonomní územní plány a prostorová omezení](autonomous-planning.md) – metadata NGÚP, dokumentované místní adaptéry plánů, regulací a omezení, oficiální záplavové, půdní, přírodní, vodní a lesní vrstvy, oddělení právně závazných a poradních/analytických omezení, odlišení nedostupného pokrytí od ověřené absence, rozpouštěné kombinované pokrytí, výstupy a reprodukovatelnost.
- [Autonomní územní struktura](autonomous-spatial.md) – oficiální zdroje RÚIAN, katastru, VFR (včetně ověření verze a data platnosti ISUI) a ÚHDP, stávající územní, sídelní, parcelní, kategoriální a stavební struktura, validace geometrie a souřadnic, mezidistriktní konflikty ID_2 rozhodované nad původními inventáři před lokální validací, párování parcelních atributů jedna-na-jednoho po karanténě, oddělené surové a přijaté inventáře s propagací částečné úplnosti, rozpouštěné oříznuté stopy, konfigurovatelné nastavení hustoty, časová kompatibilita po jednotlivých polích, výstupy a reprodukovatelnost.
- [Podmíněná potřeba bydlení](autonomous-housing-demand.md) – scénáře domácností a bytů z ověřeného základu, požadavky na výstavbu, náhrady a aktivace, migrační kapacitní diagnostika, populační cíle, citlivosti a validační záruky.
- [Složitelná mezidoménová analýza](autonomous-composition.md) – skládání domén, uzavření a přepisy závislostí, vyloučení vnořených interních běhů, mezidoménová konzistence, částečné selhání, konsolidované podklady a řetězce zdrojů a reprodukovatelnost.
- [Podmíněné fiskální důsledky demografických scénářů](autonomous-fiscal.md) – využití ověřených vstupů, plný přepočet RUD, předpoklady, baseline, citlivosti, validace a omezení.
- [Průvodce pracovním postupem](workflow.md) – dostupné příkazy, vstupní formáty, výstupy a reprodukovatelnost.
- [Architektura projektu](architecture.md) – struktura zdrojového kódu, jednotlivé komponenty a ověřování změn.
- [Metodické instrukce pro AI agenty (skills)](skills.md) – analytické postupy a instalace pro Codex nebo Claude Code.
- [Stav jednotlivých komponent](extraction-status.md) – převod z původního projektu Litovel v datech, ověření přenositelnosti a zbývající vývojové práce.

## Licence

Software je dostupný pod licencí AGPL-3.0-only. Původní dokumentace, metodika a textové instrukce pro AI agenty jsou dostupné pod licencí CC BY-SA 4.0.

Závislosti třetích stran a nezávisle získaná vstupní data podléhají vlastním licenčním podmínkám.

Viz [licence jednotlivých komponent](../LICENSES/COMPONENTS.md) a [informace o součástech třetích stran](../THIRD-PARTY-NOTICES.md).