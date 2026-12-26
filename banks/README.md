# The four-bank pack (`banks/`)

Eight 100% synthetic statement samples from four high-frequency Western commercial / digital
banks, each with a truth JSON the test suite holds the CLI to. No real bank, person, account or
amount appears anywhere — every name, reference and figure is invented.

| Bank | Clean half (exit 0) | Trap half (exit 1) | Trap |
| --- | --- | --- | --- |
| Wise Business Multi-Currency | `wise-business-multi-currency-ok.csv` | `wise-business-fee-split-break.csv` | A fee split out as its own row that the Balance column never moves for: `RUNNING_BALANCE_BREAK` + `BALANCE_MISMATCH` |
| Mercury Startup Checking | `mercury-startup-checking-ok.csv` | `mercury-startup-sign-flip.csv` | An ACH refund in the Debit column as `-450.00`: `SIGN_FLIP_SUSPECTED` + `NEGATIVE_IN_SIGNED_COLUMN` |
| Capital One Spark Business | `capital-one-spark-refund-ok.qbo` | `capital-one-spark-duplicate-fitid.qbo` | One FITID on two rows (a double import): `DUPLICATE_FITID` |
| Wells Fargo Business Choice | `wells-fargo-business-choice-ok.csv` | `wells-fargo-one-cent-drift.csv` | Closing balance 0.01 short: `BALANCE_OFF_BY_ONE_CENT` + `RUNNING_BALANCE_OFF_BY_ONE_CENT` |

Each `banks/truth/<name>.json` declares the bank, the sample, a note and the expected audit: the
CLI exit code and, per ledger, the currency, the opening and closing balances in minor units and
the full multiset of error and warning codes. The truth was verified against the CLI, not written
from memory; `tests/test_bank_pack.py` re-checks every sample on every test run.

Run one yourself:

```bash
python3 bsaudit.py banks/samples/wise-business-fee-split-break.csv
python3 bsaudit.py banks/samples/*.csv banks/samples/*.qbo --format json   # exit 1: the traps fail
```