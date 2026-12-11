# KanciapaSMP Discord Status Bot

Bot Discord napisany w języku Python (`discord.py`, `mcstatus`, `python-dotenv`, `tzdata`), który monitoruje serwer Minecraft **KanciapaSMP** (`kanciapasmp.pl`) i wyświetla aktualną liczbę graczy online w swoim statusie.

## Funkcjonalność

- **Tryb przedstartowy (do 11.12.2026 20:00 czasu polskiego)**: status **Zaraz wracam (Idle)** + aktywność **Ogląda (Watching)**: `Start serwera o 20:00 | za {czas}`. Po 20:00 bot automatycznie przełącza się w tryb monitorowania serwera.
- Co `30` sekund (konfigurowalne w `.env`) odpytuje serwer Minecraft Java Edition (`kanciapasmp.pl`, domyślny port `25565` z obsługą rekordów SRV).
- **Serwer online**: status **Online** (zielony) + aktywność **W grze (Playing)**: `kanciapasmp.pl | {online}/{max} graczy`.
- **Serwer offline / timeout / błąd połączenia**: status **Nie przeszkadzać (Do Not Disturb)** (czerwony) + aktywność **Ogląda (Watching)**: `Serwer wyłączony`.
- Odporność na błędy sieciowe oraz przejrzyste logowanie zdarzeń w konsoli.

## Wdrożenie na Railway

1. Utwórz nowy projekt na [Railway](https://railway.com) i wybierz **Deploy from GitHub repo** (`szymoon2006/kanciapasmp-bot`).
2. W zakładce **Variables** dodaj zmienne środowiskowe:
   - `DISCORD_TOKEN` — token bota z Discord Developer Portal *(wymagane)*
   - `MC_SERVER_IP=kanciapasmp.pl` *(opcjonalne, wartość domyślna)*
   - `MC_SERVER_PORT=25565` *(opcjonalne, wartość domyślna)*
   - `CHECK_INTERVAL=30` *(opcjonalne, wartość domyślna)*
   - `LAUNCH_AT=2026-12-11T20:00:00+01:00` *(opcjonalne; domyślnie 11.12.2026 20:00 czasu polskiego, wpisz `off` aby wyłączyć)*
3. Railway automatycznie zainstaluje pakiety z `requirements.txt` i uruchomi bota komendą `python bot.py` (zdefiniowaną w `Procfile` i `railway.json`).

## Uruchomienie lokalne (Windows PowerShell)

1. Uzupełnij `DISCORD_TOKEN` w pliku `.env`.
2. Uruchom bota:

```powershell
.\venv\Scripts\python.exe bot.py
```
