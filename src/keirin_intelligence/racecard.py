"""Hand-entered real race cards (races.csv / entries.csv / results.csv).

Real data enters this project only as rows a person typed from a public race card.
Automated retrieval is out of scope: keirin.jp disallows robots, and other sites'
terms must be reviewed per docs/DATA_LICENSING.md before any automation.
"""

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from keirin_intelligence.domain import require_aware

STYLES = {"逃", "両", "追"}
# Optional "直近4か月" columns printed on the public race card. Rates are percentages
# (0-100); kimarite_* are win-method counts. Blank = not entered.
FORM_RATES = ("win_rate_4m", "top2_rate_4m", "top3_rate_4m")
KIMARITE = ("kimarite_nige", "kimarite_makuri", "kimarite_sashi", "kimarite_mark")


@dataclass(frozen=True)
class CardEntry:
    car_number: int
    name: str
    rider_class: str
    prefecture: str
    score: float
    style: str
    line_group: int
    line_pos: int
    win_rate_4m: float | None = None
    top2_rate_4m: float | None = None
    top3_rate_4m: float | None = None
    kimarite_nige: int | None = None
    kimarite_makuri: int | None = None
    kimarite_sashi: int | None = None
    kimarite_mark: int | None = None

    def __post_init__(self) -> None:
        if not 1 <= self.car_number <= 9:
            raise ValueError(f"car_number must be 1-9: {self.car_number}")
        if self.style not in STYLES:
            raise ValueError(f"style must be one of {sorted(STYLES)}: {self.style!r}")
        if not 0 < self.score < 200:
            raise ValueError(f"score out of range for car {self.car_number}: {self.score}")
        if self.line_group < 1 or self.line_pos < 1:
            raise ValueError(f"line_group/line_pos must be positive for car {self.car_number}")
        rates = [getattr(self, name) for name in FORM_RATES]
        if any(r is not None and not 0 <= r <= 100 for r in rates):
            raise ValueError(f"4-month rates must be 0-100 (%) for car {self.car_number}: {rates}")
        present = [r for r in rates if r is not None]
        if present != sorted(present):
            raise ValueError(f"win <= top2 <= top3 rate expected for car {self.car_number}")
        if any((getattr(self, k) or 0) < 0 for k in KIMARITE):
            raise ValueError(f"kimarite counts must be >= 0 for car {self.car_number}")


@dataclass(frozen=True)
class RaceCard:
    race_id: str
    race_date: date
    venue: str
    race_number: int
    grade: str
    betting_cutoff_at: datetime
    source: str
    observed_at: datetime
    entered_at: datetime
    entries: tuple[CardEntry, ...]
    # Optional pre-race weather, hand-entered. back_wind_mps: + = headwind on the back
    # straight, - = tailwind, None = not entered. wet: track visibly wet.
    back_wind_mps: float | None = None
    wet: bool | None = None

    def __post_init__(self) -> None:
        for name in ("betting_cutoff_at", "observed_at", "entered_at"):
            require_aware(getattr(self, name), name)
        cars = [e.car_number for e in self.entries]
        if len(cars) < 2 or len(set(cars)) != len(cars):
            raise ValueError(f"{self.race_id}: need >=2 entries with unique car numbers")
        lines: dict[int, list[int]] = defaultdict(list)
        for e in self.entries:
            lines[e.line_group].append(e.line_pos)
        for group, positions in lines.items():
            if sorted(positions) != list(range(1, len(positions) + 1)):
                raise ValueError(f"{self.race_id}: line {group} positions must be 1..n")

    @property
    def label(self) -> str:
        return f"{self.venue} {self.race_number}R"

    def lines(self) -> list[list[CardEntry]]:
        """Lines ordered by group number, each ordered front to back."""
        grouped: dict[int, list[CardEntry]] = defaultdict(list)
        for e in self.entries:
            grouped[e.line_group].append(e)
        return [sorted(grouped[g], key=lambda e: e.line_pos) for g in sorted(grouped)]

    def formation(self) -> str:
        """Japanese-style line notation, e.g. '1-4 / 7-2-5 / 3'."""
        return " / ".join("-".join(str(e.car_number) for e in line) for line in self.lines())


@dataclass(frozen=True)
class RaceResult:
    race_id: str
    order: tuple[int, ...]  # car numbers finishing 1st, 2nd, 3rd... (DNF/DSQ omitted)


def _parse_dt(value: str, field: str) -> datetime:
    parsed = datetime.fromisoformat(value.strip())
    require_aware(parsed, field)
    return parsed


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def _opt(row: dict[str, str], name: str, cast: type) -> float | int | None:
    value = row.get(name, "")
    return cast(value) if value else None


def load_cards(data_dir: Path) -> dict[str, RaceCard]:
    entries_by_race: dict[str, list[CardEntry]] = defaultdict(list)
    for row in _read(data_dir / "entries.csv"):
        entries_by_race[row["race_id"]].append(
            CardEntry(
                car_number=int(row["car"]),
                name=row["name"],
                rider_class=row["rider_class"],
                prefecture=row["prefecture"],
                score=float(row["score"]),
                style=row["style"],
                line_group=int(row["line_group"]),
                line_pos=int(row["line_pos"]),
                **{k: _opt(row, k, float) for k in FORM_RATES},
                **{k: _opt(row, k, int) for k in KIMARITE},
            )
        )
    cards: dict[str, RaceCard] = {}
    for row in _read(data_dir / "races.csv"):
        race_id = row["race_id"]
        if race_id in cards:
            raise ValueError(f"duplicate race_id {race_id}")
        cards[race_id] = RaceCard(
            race_id=race_id,
            race_date=date.fromisoformat(row["race_date"]),
            venue=row["venue"],
            race_number=int(row["race_number"]),
            grade=row["grade"],
            betting_cutoff_at=_parse_dt(row["betting_cutoff_at"], "betting_cutoff_at"),
            source=row["source"],
            observed_at=_parse_dt(row["observed_at"], "observed_at"),
            entered_at=_parse_dt(row["entered_at"], "entered_at"),
            entries=tuple(sorted(entries_by_race.pop(race_id, []), key=lambda e: e.car_number)),
            back_wind_mps=float(row["back_wind_mps"]) if row.get("back_wind_mps") else None,
            wet={"1": True, "0": False}.get(row.get("wet", "")),
        )
    if entries_by_race:
        raise ValueError(f"entries without races.csv row: {sorted(entries_by_race)}")
    return cards


def load_results(data_dir: Path) -> dict[str, RaceResult]:
    path = data_dir / "results.csv"
    if not path.exists():
        return {}
    finishes: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for row in _read(path):
        if row["finish"] and int(row["finish"]) > 0:
            finishes[row["race_id"]].append((int(row["finish"]), int(row["car"])))
    return {
        race_id: RaceResult(race_id, tuple(car for _, car in sorted(rows)))
        for race_id, rows in finishes.items()
    }


@dataclass(frozen=True)
class Velodrome:
    name: str
    prefecture: str
    lap_m: float
    straight_m: float | None
    cant_deg: float | None
    indoor: bool


def default_velodromes() -> dict[str, Velodrome]:
    """The bundled 43-venue table (works from a source checkout / editable install)."""
    return load_velodromes(Path(__file__).resolve().parents[2] / "data" / "reference" / "velodromes.csv")


def load_velodromes(path: Path) -> dict[str, Velodrome]:
    """Venue facts (data/reference/velodromes.csv); blank straight/cant stay None."""
    def num(value: str) -> float | None:
        return float(value) if value else None

    return {
        row["venue"]: Velodrome(
            name=row["venue"],
            prefecture=row["prefecture"],
            lap_m=float(row["lap_m"]),
            straight_m=num(row["straight_m"]),
            cant_deg=num(row["cant_deg"]),
            indoor=row["indoor"] == "1",
        )
        for row in _read(path)
    }
