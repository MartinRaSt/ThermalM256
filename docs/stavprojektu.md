# Stav projektu Thermal_M256

## Popis projektu
Adaptace software pro termální kameru AMPBANK M256 z platformy Raspberry Pi na Windows PC a rozšíření funkcionality.

## Aktuální stav k 12. květnu 2026
- [x] Analýza původního kódu `M256.py` (Raspberry Pi verze).
- [x] Vytvoření verze pro PC: `M256_PC.py`.
- [x] Implementace ukládání teplotní matice do CSV.
- [x] Optimalizace pro Windows (použití `CAP_DSHOW`, odstranění Linux závislostí).

## Soubory
- `M256.py`: Původní kód pro Raspberry Pi (Ivan Gordeyev/Les Wright).
- `M256_PC.py`: Nová verze pro Windows PC.
- `stavprojektu.md`: Tento přehled.

## Funkce M256_PC.py
- Zobrazení termálního obrazu v reálném čase.
- Automatická detekce kamery na Windows.
- **Klávesa 'k'**: Uloží matici 256x192 teplot do CSV souboru.
- **Klávesa 'p'**: Uloží vizuální snímek (PNG).
- Nahrávání videa, změna barevných palet, úprava kontrastu a rozmazání.

## Další kroky
- Fyzické otestování s připojenou kamerou na Windows.
- Případná kalibrace teplotních konstant, pokud se budou lišit od RPi verze.
