# Municipal Development Framework

[![CI](https://github.com/honza-kasik/municipal-development-framework/actions/workflows/ci.yml/badge.svg)](https://github.com/honza-kasik/municipal-development-framework/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/honza-kasik/municipal-development-framework)](https://github.com/honza-kasik/municipal-development-framework/releases/latest)
![Python 3.12–3.14](https://img.shields.io/badge/python-3.12%E2%80%933.14-blue)
![Licence: AGPL-3.0](https://img.shields.io/badge/licence-AGPL--3.0-green)

[English](../README.md)

**Analýza českých obcí založená na datech: od obyčejné otázky po zveřejněný web, kde má
každé číslo uvedený zdroj.**

Zeptejte se AI agenta třeba *„Jak se do roku 2040 změní počet obyvatel Telče a co to
znamená pro bydlení a rozpočet města?“*. Framework najde oficiální veřejná data, ověří
je, provede deterministické a otestované výpočty a vytvoří statický web, na kterém
každé číslo odkazuje na svůj zdroj.

**Ukázka:** [Litovel 2040](https://litovle.cz/data/), kompletní výhled pro město
s 9 400 obyvateli vytvořený tímto frameworkem.

<p align="center">
  <a href="https://litovle.cz/data/"><img src="images/litovel-overview.jpg" alt="Přehled Litovel 2040: skutečný vývoj počtu obyvatel a podmíněné scénáře do roku 2040" width="49%"></a>
  <a href="https://litovle.cz/data/mapy.html"><img src="images/litovel-map.jpg" alt="Offline mapa územního plánu s plochami posuzovanými pro výstavbu" width="49%"></a>
</p>

## Proč

Porozumět tomu, jak se obec mění, by nemělo vyžadovat placenou analytickou platformu ani
smlouvu s poradenskou firmou. Data jsou veřejná: registr obyvatel, rozpočty obcí,
pravidla rozpočtového určení daní, sčítání, katastr a územní plány. Chybí jen způsob, jak
je správně propojit a výsledek ukázat tak, aby si ho mohl kdokoli ověřit.

Framework je určený občanům, zastupitelům, novinářům, výzkumníkům i úřadům. Jazykové
modely řídí postup a vysvětlují výsledky. **Čísla nikdy nevytvářejí.**

## Na co odpovídá

Třináct analytických oblastí. Každá je samostatný automatizovaný postup, který si sám
získá a ověří data:

| Oblast | Na jakou otázku odpovídá | Příkaz |
| --- | --- | --- |
| Obyvatelstvo | Jak se měnil počet obyvatel, kdo se stěhuje a jaké jsou možné scénáře do zvoleného roku? | `demography` |
| Finance obce | Kolik obec vybírá a utrácí, za jaké služby a jak si stojí proti podobným obcím? | `finance` |
| Rozpočtové určení daní (RUD) | Jaký podíl na celostátních daních obec podle platného zákona dostává a proč? | `rud` |
| Fiskální scénáře | Jak by se příjmy z RUD změnily v jednotlivých demografických scénářích? | `fiscal` |
| Bydlení | Kolik se postavilo, jaký je bytový fond a kdo v něm bydlí? | `housing` |
| Potřeba bydlení | Kolik obydlených bytů by jednotlivé scénáře vyžadovaly a kolik výstavby? | `housing-demand` |
| Území | Jak je území členěné, co je na něm evidované a jak hustě je zastavěné? | `spatial` |
| Územní plány | Které plochy účinný plán vymezuje a jaká záplavová, přírodní, půdní a vodní omezení na nich platí? | `spatial-planning` |
| Kapacita výstavby | Kolik bytů by se do vymezených ploch vešlo za výslovně uvedených předpokladů a jak to odpovídá potřebě podle scénářů? | `spatial-capacity` |
| Základní služby | Kde jsou registrované školy, lékaři a lékárny a jak daleko je to k nejbližším z každé části obce? | `services` |
| Dojížďka | Kam obyvatelé dojíždějí do práce a do školy a kdo do obce přijíždí? | `commuting` |
| Veřejná doprava | Kolik spojů autobusem a vlakem jede z obce a jejích částí do okolních měst a kdy? | `transport` |
| Podobné obce | Roste nebo ubývá obyvatel rychleji než v podobně velkých obcích v okolí? | `population-peers` |
| Odpady | Kolik odpadu obec produkuje a třídí, kolik na něj doplácí a jak jsou na tom podobné obce? | `waste` |

Příkaz `compose` spojí libovolnou kombinaci oblastí do jedné konzistentní analýzy
a `publish-composition` z ní vytvoří web.

## Jak to funguje

```mermaid
flowchart LR
    Q["Otázka<br/>v přirozeném jazyce"] --> A["AI agent<br/>(Codex, Claude Code)"]
    A --> W["Postupy oblastí<br/>získat · ověřit · spočítat"]
    S[("Oficiální zdroje<br/>ČSÚ · MONITOR · ČÚZK<br/>NGÚP · VÚV · AOPK")] --> W
    W --> C["Kompozice<br/>kontrola konzistence<br/>propouštění evidence"]
    C --> P["Statický web<br/>grafy · mapy · přesné tabulky"]
    C --> I["Samostatná<br/>interpretace AI"]
    P --> H["Kontrola<br/>a schválení člověkem"]
    I --> H
```

- **Deterministické jádro:** každé číslo pochází z otestovaného kódu v Pythonu s pevně
  danými vstupy. Agent volí postup a výsledky vykládá. Nepočítá.
- **Evidence ke každému číslu:** každá zveřejněná hodnota má identifikátor zjištění,
  zdroj a stav použitelnosti. Pokud se zobrazená hodnota liší od své evidence,
  publikační nástroj stránku nevytvoří.
- **Při pochybnosti nic:** odmítnuté, nedostupné nebo rozporné vstupy se nikdy
  nenahrazují nulou ani odhadem. Zůstávají viditelně nedostupné a výsledky, které na nich
  závisejí, se nezveřejní.
- **Scénáře, ne předpovědi:** projekce jsou označené jako podmíněné uvedenými
  předpoklady. Domácnosti, obydlené byty, registrované byty a obyvatelé se nikdy
  nezaměňují.
- **Reprodukovatelnost:** mezipaměť zdrojů adresovaná obsahem, opakované spuštění offline,
  analytická identita oddělená od záznamu o spuštění a detekce neoprávněných změn
  u znovu použitých výsledků.
- **Přístupný výstup:** web funguje offline i bez JavaScriptu. Každý graf má tabulku
  přesných hodnot a zobrazení se kontroluje ve skutečném prohlížeči na mobilu, tabletu
  i počítači.
- **Rozhoduje člověk:** deterministické výsledky, text od AI a schválení člověkem jsou
  oddělené záznamy. Zveřejnění navenek vyžaduje výslovný souhlas.

## Rychlý start s agentem

Naklonujte repozitář a otevřete v něm [Codex](https://openai.com/codex/) nebo
[Claude Code](https://claude.com/claude-code). Pak se zeptejte:

> Analyzuj, jak se měnil počet obyvatel Telče, a vytvoř projekci do roku 2040. Vysvětli
> výsledky, uveď zdroje a popiš předpoklady.

Agent připraví prostředí, spustí postupy v samostatném pracovním adresáři, zkontroluje
validaci a evidenci a odpoví výkladem s odkazy na zdroje. Žádná data nemusíte
připravovat. Analytické postupy jsou popsané v [agentních dovednostech](skills.md), které
lze nainstalovat i do jiných projektů.

Framework je zdarma. Komerční AI agent může mít vlastní předplatné nebo poplatky za
použití.

## Použití z příkazové řádky

Všechny postupy fungují i bez AI agenta. Potřebujete Python 3.12–3.14.

```sh
git clone https://github.com/honza-kasik/municipal-development-framework.git
cd municipal-development-framework
python3.12 -m venv .venv && . .venv/bin/activate
python -m pip install ".[spatial]"

# Pracujte v samostatném adresáři pro danou obec.
mkdir -p ~/municipal-analysis/telc && cd ~/municipal-analysis/telc

municipal-framework compose Telč --domains all --to 2040 --runs-root runs --out runs/composition
municipal-framework publish-composition runs/composition --out site/telc
# pak otevřete site/telc/index.html v prohlížeči
```

`compose` si chybějící běhy jednotlivých oblastí získá sám a kompatibilní existující
použije znovu. Jednotlivé oblasti lze spustit i samostatně, například
`municipal-framework demography Telč --to 2040`. Přepínač `--offline` zopakuje výpočet
z ověřených dat v mezipaměti. Územní plány, které nejsou zveřejněné ve strojově čitelné
podobě, se načítají přes zdokumentované lokální adaptéry (`--plan-data`, `--regulations`).
Bez adaptéru jsou výsledky závislé na plánu označené jako nedostupné a ostatní oblasti se
zveřejní. Všechny volby popisuje [průvodce postupy](workflow.md).

| Volitelné rozšíření | K čemu slouží |
| --- | --- |
| `".[spatial]"` | Prostorové oblasti (území, územní plány, kapacita) a mapy |
| `".[audit]"` | Vytěžování PDF pro audit dokumentů |
| `".[economy]"` | Podpora starších souborů Excel |

## Kvalita

- Při každé změně běží v CI zhruba 440 automatických testů. Pokrývají mimo jiné
  zablokování výsledků po fatální chybě, detekci neoprávněných změn a opakované spuštění
  offline.
- Každý web musí před zápisem projít 13 publikačními kontrolami. U webu Litovle to
  znamená asi 5 000 zobrazených čísel ověřených proti evidenci. Kontroly hlídají také,
  že se na stránky nedostane žádná nedostupná hodnota, že scénářová data končí
  v platném horizontu, že mapové vrstvy jsou platné, že odkazy a offline soubory
  existují, že text je srozumitelný a že web neobsahuje soukromé údaje o spuštění.
- Nové prvky publikace se před vydáním kontrolují ve vykresleném prohlížeči
  s JavaScriptem i bez něj.

## Stav a plány

Všech třináct oblastí funguje od začátku do konce na skutečných obcích a referenčním
případem je Litovel. Plánované nebo otevřené:

- počty zahraničního stěhování
- strategická práce nad ověřenými daty, s výslovnými hodnotovými volbami a variantou
  „nic nedělat“

Framework nemodeluje ceny ani dostupnost bydlení. Neposuzuje vlastnictví pozemků,
kapacitu infrastruktury ani ekonomickou proveditelnost výstavby a nedává strategická
doporučení. Tato omezení jsou záměrná a každý vygenerovaný web je uvádí.

## Dokumentace

Podrobná dokumentace je v angličtině:

- [Průvodce postupy](workflow.md): příkazy, vstupy, výstupy, publikace
- [Architektura](architecture.md): struktura kódu, komponenty, ověřování
- [Vydávání verzí](releasing.md): číslování verzí a postup vydání
- [Agentní dovednosti](skills.md): postupy pro Codex a Claude Code
- Smlouvy jednotlivých oblastí:
  - [obyvatelstvo](autonomous-demography.md)
  - [finance](autonomous-finance.md)
  - [RUD](autonomous-rud.md)
  - [fiskální scénáře](autonomous-fiscal.md)
  - [bydlení](autonomous-housing.md)
  - [potřeba bydlení](autonomous-housing-demand.md)
  - [území](autonomous-spatial.md)
  - [územní plány](autonomous-planning.md)
  - [kapacita výstavby](autonomous-spatial-capacity.md)
  - [základní služby](autonomous-services.md)
  - [dojížďka](autonomous-commuting.md)
  - [veřejná doprava](autonomous-transport.md)
  - [podobné obce](autonomous-population-peers.md)
  - [odpady](autonomous-waste.md)
  - [kompozice](autonomous-composition.md)
- [Stav komponent](extraction-status.md): převzetí z původního projektu pro Litovel

## Zapojení

Chyby, opravy datových zdrojů i dotazy můžete hlásit jako
[GitHub issues](https://github.com/honza-kasik/municipal-development-framework/issues).
Pokud se vám některé zveřejněné číslo nezdá, uveďte adresu stránky a sekci. Každý
vygenerovaný web má registr tvrzení (`claim-register.csv`), který ke každému zobrazenému
číslu uvádí jeho evidenci.

## Licence

Software je licencován AGPL-3.0-only. Původní dokumentace, metodika a agentní dovednosti
jsou pod CC BY-SA 4.0. Závislosti třetích stran a získaná data mají vlastní podmínky. Viz
[práva komponent](../LICENSES/COMPONENTS.md) a [oznámení třetích stran](../THIRD-PARTY-NOTICES.md).
