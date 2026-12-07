# Nozzle fit tool

Berekent of een laserstraal in een snijnozzle past (toegestane focusrange
t.o.v. de plaat), en toont dit in een 2D-doorsnede/grafiek en een 3D-weergave.

De reken-logica is 1-op-1 overgenomen uit `Focus range calculation - Precitec
3.xlsx` (Gaussian-beam voortplanting + nozzle/kop-geometrie). Zie
[tests/test_fit.py](tests/test_fit.py) — die vergelijkt de uitkomst met de
referentiewaarden uit de Excel-sheet.

## Installatie

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## Starten

```powershell
.\.venv\Scripts\Activate.ps1
python main.py
```

Dit opent een los desktopvenster (geen browser nodig).

## Tests

```powershell
python -m pytest -q
```

## Data uitbreiden

- `src/nozzle_fit_tool/data/nozzles.json` — nozzle-database (uit de Excel-sheet 'Nozzle database').
- `src/nozzle_fit_tool/data/sources.json` — laserbronnen (BPP, golflengte, vezeldiameter).
- `src/nozzle_fit_tool/data/cutting_heads.json` — snijkoppen (magnificatie, focusrange, kopgeometrie).
- `src/nozzle_fit_tool/data/machines.json` — machinetypes (puur label, telt niet mee in de berekening).

Voeg een nieuw object toe aan de bijbehorende JSON-lijst om een nieuwe bron/
snijkop/machine/nozzle beschikbaar te maken in de tool — er is geen code-wijziging
nodig.

## Build tot standalone .exe

```powershell
.\.venv\Scripts\Activate.ps1
pip install pyinstaller
pyinstaller --name "NozzleFitTool" --onefile --windowed ^
  --add-data "src\nozzle_fit_tool\data;nozzle_fit_tool/data" ^
  main.py
```

De `.exe` komt in `dist\NozzleFitTool.exe` te staan en is te delen met collega's
zonder dat zij Python hoeven te installeren.

## Bekende vereenvoudigingen (v1)

- De plaat (materiaal) wordt in de 2D/3D-weergave als vlak getekend; de kanteling
  door een bevelhoek wordt nog niet visueel weergegeven (de berekening zelf
  houdt wel rekening met de bevelhoek via dTCP).
- Er is nu één bron, één snijkop en één machinetype gedefinieerd (de dataset uit
  de meegeleverde Excel-sheet). Voeg er zelf meer toe via de JSON-bestanden
  zodra je de specs hebt.
