import argparse
import json
from pathlib import Path
from .pipeline import DEFAULT_BUNDLE, H1Forecaster, evaluate, read_history


def main():
    parser = argparse.ArgumentParser(description='H1 only: XGBoost demand, LSTM solar and wind')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('predict', help='Predict the next hour from observed history')
    p.add_argument('--history', type=Path, required=True)
    p.add_argument('--bundle', type=Path, default=DEFAULT_BUNDLE)
    p.add_argument('--output', type=Path)
    e = sub.add_parser('evaluate', help='Replay frozen validation or test data without fitting')
    e.add_argument('--data', type=Path, required=True)
    e.add_argument('--bundle', type=Path, default=DEFAULT_BUNDLE)
    e.add_argument('--output', type=Path, required=True)
    e.add_argument('--partition', choices=['validation', 'test'], default='test')
    t = sub.add_parser('train', help='Train fresh H1 predictors under frozen 90/5/5')
    t.add_argument('--data', type=Path, required=True)
    t.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'predict':
        result = H1Forecaster(args.bundle).forecast_next(read_history(args.history))
        text = json.dumps(result, indent=2)
        if args.output:
            if args.output.exists():
                raise FileExistsError(args.output)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding='utf-8')
        print(text)
    elif args.command == 'evaluate':
        print(evaluate(args.data, args.output, args.bundle, args.partition).to_string(index=False))
    else:
        from .train import train_h1
        train_h1(args.data, args.output)


if __name__ == '__main__':
    main()
