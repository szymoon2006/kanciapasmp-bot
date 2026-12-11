import asyncio
import logging
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import discord
from discord.ext import tasks
from dotenv import load_dotenv
from mcstatus import JavaServer


# Konfiguracja przejrzystego logowania w konsoli
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("KanciapaSMP")
logging.getLogger("discord").setLevel(logging.WARNING)


def _get_warsaw_tz() -> tzinfo:
    try:
        return ZoneInfo("Europe/Warsaw")
    except ZoneInfoNotFoundError:
        logger.warning(
            "Brak bazy stref czasowych tzdata dla Europe/Warsaw — używam stałego przesunięcia UTC+01:00 (CET)."
        )
        return timezone(timedelta(hours=1))


WARSAW_TZ = _get_warsaw_tz()
DEFAULT_MC_IP = "kanciapasmp.pl"
DEFAULT_MC_PORT = 25565
DEFAULT_CHECK_INTERVAL = 30
DEFAULT_MC_TIMEOUT = 5.0
DEFAULT_LAUNCH_AT = datetime(2026, 12, 11, 20, 0, 0, tzinfo=WARSAW_TZ)
TOKEN_PLACEHOLDER = "wklej_tutaj_token_swojego_bota"
OFFLINE_STATUS_TEXT = "Serwer wyłączony"


@dataclass(frozen=True)
class BotConfig:
    discord_token: str
    mc_server_ip: str
    mc_server_port: int
    check_interval: int
    mc_timeout: float
    launch_at: Optional[datetime]


@dataclass(frozen=True)
class PresenceState:
    status: discord.Status
    activity_type: discord.ActivityType
    activity_text: str


def _parse_int_env(name: str, default: int, min_value: int, max_value: Optional[int] = None) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        logger.warning(
            "Nieprawidłowa wartość zmiennej %s=%r. Używam wartości domyślnej: %d.",
            name,
            raw,
            default,
        )
        return default

    if value < min_value or (max_value is not None and value > max_value):
        logger.warning(
            "Wartość zmiennej %s=%d jest poza dozwolonym zakresem. Używam wartości domyślnej: %d.",
            name,
            value,
            default,
        )
        return default
    return value


def _parse_float_env(name: str, default: float, min_value: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        logger.warning(
            "Nieprawidłowa wartość zmiennej %s=%r. Używam wartości domyślnej: %.1f.",
            name,
            raw,
            default,
        )
        return default

    if value < min_value:
        logger.warning(
            "Wartość zmiennej %s=%.1f jest zbyt mała. Używam wartości domyślnej: %.1f.",
            name,
            value,
            default,
        )
        return default
    return value


def _parse_launch_at_env(name: str, default: Optional[datetime]) -> Optional[datetime]:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default

    cleaned = raw.strip()
    if cleaned.lower() in {"off", "none", "false", "0"}:
        return None

    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        logger.warning(
            "Nieprawidłowy format zmiennej %s=%r (oczekiwano ISO 8601, np. 2026-12-11T20:00:00+01:00). "
            "Używam wartości domyślnej.",
            name,
            raw,
        )
        return default

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=WARSAW_TZ)
    return parsed.astimezone(WARSAW_TZ)


def load_config() -> BotConfig:
    load_dotenv()

    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token or token == TOKEN_PLACEHOLDER:
        logger.error(
            "Brak poprawnego tokenu DISCORD_TOKEN. "
            "Ustaw zmienną DISCORD_TOKEN w pliku .env (lub w zmiennych środowiskowych Railway) "
            "i uruchom bota ponownie."
        )
        sys.exit(1)

    mc_ip = os.getenv("MC_SERVER_IP", DEFAULT_MC_IP).strip() or DEFAULT_MC_IP
    mc_port = _parse_int_env("MC_SERVER_PORT", DEFAULT_MC_PORT, min_value=1, max_value=65535)
    check_interval = _parse_int_env("CHECK_INTERVAL", DEFAULT_CHECK_INTERVAL, min_value=5)
    mc_timeout = _parse_float_env("MC_TIMEOUT", DEFAULT_MC_TIMEOUT, min_value=1.0)
    launch_at = _parse_launch_at_env("LAUNCH_AT", DEFAULT_LAUNCH_AT)

    return BotConfig(
        discord_token=token,
        mc_server_ip=mc_ip,
        mc_server_port=mc_port,
        check_interval=check_interval,
        mc_timeout=mc_timeout,
        launch_at=launch_at,
    )


def build_lookup_address(host: str, port: int) -> str:
    """Buduje adres docelowy dla mcstatus z obsługą domyślnego portu 25565 oraz rekordów SRV."""
    # Jeśli użytkownik podał już port bezpośrednio w MC_SERVER_IP (np. host:25566), nie nadpisuj go
    if ":" in host and not host.endswith("]"):
        return host
    if port == DEFAULT_MC_PORT:
        # async_lookup dla samej domeny sprawdzi rekord SRV, a w razie jego braku użyje portu 25565
        return host
    return f"{host}:{port}"


def get_prelaunch_presence(now: datetime, launch_at: Optional[datetime]) -> Optional[PresenceState]:
    """Zwraca status przedstartowy (odliczanie do startu o 20:00), jeśli start jeszcze nie nastąpił."""
    if launch_at is None:
        return None

    now_warsaw = now.astimezone(WARSAW_TZ)
    launch_warsaw = launch_at.astimezone(WARSAW_TZ)
    if now_warsaw >= launch_warsaw:
        return None

    remaining_seconds = int((launch_warsaw - now_warsaw).total_seconds())
    launch_hour = launch_warsaw.strftime("%H:%M")

    if remaining_seconds < 60:
        activity_text = f"Start serwera o {launch_hour} | już za chwilę!"
    else:
        total_minutes = (remaining_seconds + 59) // 60
        hours, minutes = divmod(total_minutes, 60)
        if hours > 0:
            activity_text = f"Start serwera o {launch_hour} | za {hours}h {minutes:02d}m"
        else:
            activity_text = f"Start serwera o {launch_hour} | za {minutes} min"

    return PresenceState(
        status=discord.Status.idle,
        activity_type=discord.ActivityType.watching,
        activity_text=activity_text,
    )


class KanciapaBot(discord.Client):
    def __init__(self, config: BotConfig) -> None:
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.config = config
        self.lookup_address = build_lookup_address(config.mc_server_ip, config.mc_server_port)
        self._last_presence: Optional[PresenceState] = None

        # Ustawienie interwału pętli monitorującej z pliku .env
        self.monitor_server.change_interval(seconds=self.config.check_interval)

    async def setup_hook(self) -> None:
        logger.info("Inicjalizacja bota KanciapaSMP...")
        if not self.monitor_server.is_running():
            self.monitor_server.start()

    async def on_ready(self) -> None:
        # Reset cache'u statusu po (ponownym) połączeniu z Discord Gateway
        self._last_presence = None
        port_info = (
            f"{self.config.mc_server_port} (domyślny / SRV)"
            if self.config.mc_server_port == DEFAULT_MC_PORT
            else str(self.config.mc_server_port)
        )
        logger.info(
            "Bot KanciapaSMP został uruchomiony! Zalogowano jako: %s (ID: %s)",
            self.user,
            self.user.id if self.user else "nieznane",
        )
        logger.info(
            "Monitorowanie serwera %s (port: %s) co %d s.",
            self.config.mc_server_ip,
            port_info,
            self.config.check_interval,
        )
        if self.config.launch_at is not None and datetime.now(WARSAW_TZ) < self.config.launch_at:
            logger.info(
                "Aktywny status przedstartowy do %s (Europe/Warsaw). "
                "Po tej godzinie bot automatycznie wyświetli liczbę graczy online.",
                self.config.launch_at.strftime("%d.%m.%Y %H:%M"),
            )

    async def _query_minecraft_server(self) -> tuple[int, int]:
        """Odpytuje serwer Minecraft Java Edition o liczbę graczy online i maksymalną liczbę slotów."""
        server = await asyncio.wait_for(
            JavaServer.async_lookup(self.lookup_address, timeout=self.config.mc_timeout),
            timeout=self.config.mc_timeout + 2.0,
        )
        status = await asyncio.wait_for(
            server.async_status(tries=2),
            timeout=self.config.mc_timeout * 2 + 2.0,
        )
        return status.players.online, status.players.max

    async def _apply_presence(self, state: PresenceState) -> None:
        if state == self._last_presence:
            logger.info("Status bez zmian: [%s] %s", state.status.name.upper(), state.activity_text)
            return

        activity = discord.Activity(type=state.activity_type, name=state.activity_text)
        try:
            await self.change_presence(status=state.status, activity=activity)
            self._last_presence = state
            logger.info(
                "Zaktualizowano status bota: [%s] %s (%s)",
                state.status.name.upper(),
                state.activity_text,
                state.activity_type.name,
            )
        except Exception as exc:
            logger.warning("Nie udało się zaktualizować statusu na Discordzie: %s", exc)

    @tasks.loop(seconds=DEFAULT_CHECK_INTERVAL)
    async def monitor_server(self) -> None:
        prelaunch_state = get_prelaunch_presence(datetime.now(WARSAW_TZ), self.config.launch_at)
        if prelaunch_state is not None:
            await self._apply_presence(prelaunch_state)
            return

        try:
            online, max_players = await self._query_minecraft_server()
            state = PresenceState(
                status=discord.Status.online,
                activity_type=discord.ActivityType.playing,
                activity_text=f"{self.config.mc_server_ip} | {online}/{max_players} graczy",
            )
        except (asyncio.TimeoutError, TimeoutError):
            logger.warning(
                "Przekroczono czas oczekiwania (timeout %.1fs) podczas łączenia z serwerem %s.",
                self.config.mc_timeout,
                self.lookup_address,
            )
            state = PresenceState(
                status=discord.Status.dnd,
                activity_type=discord.ActivityType.watching,
                activity_text=OFFLINE_STATUS_TEXT,
            )
        except OSError as exc:
            logger.warning(
                "Błąd sieciowy podczas łączenia z serwerem %s: %s",
                self.lookup_address,
                exc,
            )
            state = PresenceState(
                status=discord.Status.dnd,
                activity_type=discord.ActivityType.watching,
                activity_text=OFFLINE_STATUS_TEXT,
            )
        except Exception as exc:
            logger.warning(
                "Nie udało się pobrać statusu serwera %s (%s: %s).",
                self.lookup_address,
                type(exc).__name__,
                exc,
            )
            state = PresenceState(
                status=discord.Status.dnd,
                activity_type=discord.ActivityType.watching,
                activity_text=OFFLINE_STATUS_TEXT,
            )

        await self._apply_presence(state)

    @monitor_server.before_loop
    async def before_monitor_server(self) -> None:
        await self.wait_until_ready()

    @monitor_server.error
    async def monitor_server_error(self, error: BaseException) -> None:
        logger.error(
            "Nieoczekiwany błąd w pętli monitorowania serwera: %s",
            error,
            exc_info=error,
        )


def main() -> None:
    logger.info("Uruchamianie bota KanciapaSMP...")
    config = load_config()
    bot = KanciapaBot(config)
    try:
        bot.run(config.discord_token, log_handler=None)
    except discord.LoginFailure:
        logger.error("Nieprawidłowy token DISCORD_TOKEN. Sprawdź wartość w konfiguracji.")
        sys.exit(1)
    except KeyboardInterrupt:
        logger.info("Zatrzymano bota KanciapaSMP przez użytkownika.")
    except Exception as exc:
        logger.critical("Krytyczny błąd bota KanciapaSMP: %s", exc, exc_info=exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
