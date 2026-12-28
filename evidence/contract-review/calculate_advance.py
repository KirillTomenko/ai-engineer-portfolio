"""Calculate an advance from values already checked by a human; no LLM."""
import argparse
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--total', required=True, type=Decimal, help='Human-verified RUB amount')
    p.add_argument('--percent', required=True, type=Decimal, help='Human-verified advance percent')
    a = p.parse_args()
    if not a.total.is_finite() or not a.percent.is_finite() or a.total < 0 or not 0 <= a.percent <= 100:
        p.error('Nonnegative finite amount and percentage between 0 and 100 required')
    try:
        answer = (a.total * a.percent / Decimal(100)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        p.error('Amount outside supported decimal precision')
    print(f'calculated_advance_rub={answer} (calculated, not extracted; payment not authorised)')


if __name__ == '__main__':
    main()
