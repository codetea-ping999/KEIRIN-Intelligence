"""`keirin` command: predict / note / freeze / evaluate on hand-entered race cards.

Nothing here downloads data, places bets or posts to note.com.
"""

import argparse
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from keirin_intelligence import ledger
from keirin_intelligence.backtest import backtest, load_win_odds
from keirin_intelligence.etl import FileDropAdapter, Store, ingest
from keirin_intelligence.evaluation import walk_forward
from keirin_intelligence.governance import GateRejected
from keirin_intelligence.model import LineAwareModel
from keirin_intelligence.note import render_note
from keirin_intelligence.racecard import default_velodromes, load_cards, load_results
from keirin_intelligence.reporting import ensure_utf8_stdout
from keirin_intelligence.rights import AuditLog, Purpose, RightsGate, load_registry, reevaluate


def _model(data_dir: Path, weights_path: Path | None) -> LineAwareModel:
    path = weights_path or data_dir / "weights.json"
    if path.exists():
        return LineAwareModel(json.loads(path.read_text(encoding="utf-8")), default_velodromes())
    return LineAwareModel(venues=default_velodromes())


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdout()
    parser = argparse.ArgumentParser(prog="keirin")
    parser.add_argument("--data", type=Path, default=Path("data/real"),
                        help="folder with races.csv / entries.csv / results.csv")
    parser.add_argument("--weights", type=Path, help="weights.json (default: <data>/weights.json)")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("predict", "note", "freeze"):
        p = sub.add_parser(name)
        p.add_argument("race_id")
    sub.choices["note"].add_argument("--out", type=Path)
    ev = sub.add_parser("evaluate")
    ev.add_argument("--min-train", type=int, default=100)
    fit = sub.add_parser("fit")
    fit.add_argument("--before", help="only use races dated before YYYY-MM-DD")
    bt = sub.add_parser("backtest", help="chronological train/calibration/test backtest")
    bt.add_argument("--train-end", required=True, type=date.fromisoformat,
                    help="races before this date train the model")
    bt.add_argument("--calib-end", required=True, type=date.fromisoformat,
                    help="races from --train-end up to this date fit the calibration")
    bt.add_argument("--odds", type=Path, help="odds.csv (default: <data>/odds.csv if present)")
    review = sub.add_parser("rights-review",
                            help="list earlier commercial approvals that are no longer valid")
    review.add_argument("--audit", type=Path, default=Path("data/audit/rights.jsonl"))
    ing = sub.add_parser("ingest", help="ingest provider files through the rights gate")
    ing.add_argument("files", type=Path, nargs="+", help="races.csv / entries.csv / results.csv")
    ing.add_argument("--source", required=True, help="source_id in rights_registry.csv")
    ing.add_argument("--contract", default="", help="agreement reference the files came under")
    ing.add_argument("--observed-at", required=True, help="ISO time the provider published them")
    ing.add_argument("--store", type=Path, default=Path("data/store"))
    ing.add_argument("--research", action="store_true",
                     help="non-commercial research use (allows unlicensed/synthetic input)")
    args = parser.parse_args(argv)

    if args.command == "rights-review":
        gate = RightsGate(load_registry(), AuditLog(args.audit))
        stale = reevaluate(gate, datetime.now(UTC))
        for row in stale:
            print(json.dumps(row, ensure_ascii=False))
        print(f"{len(stale)} approval(s) must be stopped" if stale else "no stale approvals")
        return 1 if stale else 0
    if args.command == "ingest":
        now = datetime.now(UTC)
        gate = RightsGate(load_registry(), AuditLog(Path("data/audit/rights.jsonl")),
                          kill_switch_file=Path("KILL_SWITCH"))
        try:
            reports = ingest(
                FileDropAdapter(args.source, args.contract, args.files,
                                datetime.fromisoformat(args.observed_at)),
                Store(args.store), gate, now=now,
                purpose=Purpose.RESEARCH if args.research else Purpose.INGEST,
            )
        except GateRejected as err:
            print(f"refused: {err}", file=sys.stderr)
            return 2
        for r in reports:
            print(json.dumps(r.__dict__, ensure_ascii=False))
        return 0

    cards = load_cards(args.data)
    results = load_results(args.data)
    ledger_path = args.data / "ledger.jsonl"
    model = _model(args.data, args.weights)

    if args.command in ("predict", "note", "freeze"):
        card = cards[args.race_id]
        pred = model.predict(card)
        if args.command == "predict":
            for car in pred.ranked():
                print(f"{car}: win {pred.win[car]:.3f}  top3 {pred.top3[car]:.3f}")
        elif args.command == "note":
            text = render_note(
                card, pred, track_record=ledger.track_record(ledger_path, results),
                venue=default_velodromes().get(card.venue),
            )
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(text, encoding="utf-8")
                print(f"draft written: {args.out}")
            else:
                print(text)
        else:
            row = ledger.freeze(ledger_path, card, pred, model.weights, datetime.now(UTC))
            print(f"frozen {args.race_id} sha256={row['sha256']}")
    elif args.command == "evaluate":
        for board in walk_forward(
            cards, results, min_train_races=args.min_train, venues=default_velodromes()
        ):
            print(json.dumps(board.summary(), ensure_ascii=False))
    elif args.command == "backtest":
        odds_path = args.odds or args.data / "odds.csv"
        odds = load_win_odds(odds_path, cards) if odds_path.exists() else None
        try:
            report = backtest(cards, results, train_end=args.train_end,
                              calib_end=args.calib_end, odds=odds, venues=default_velodromes())
        except ValueError as err:
            print(f"cannot backtest: {err}", file=sys.stderr)
            return 2
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif args.command == "fit":
        data = [(cards[r], res) for r, res in results.items() if r in cards and res.order
                and (args.before is None or cards[r].race_date.isoformat() < args.before)]
        fitted = LineAwareModel(venues=default_velodromes()).fit(data)
        out = args.weights or args.data / "weights.json"
        out.write_text(json.dumps(fitted.weights, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"fitted on {len(data)} races -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
