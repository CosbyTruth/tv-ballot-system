# TV Ballot System

A two-round online ballot for exactly 14 participants and 8 TVs.

## How it works

1. Admin enters 14 participant names.
2. The system creates a unique private link/code for each participant.
3. Admin starts Round 1.
4. Each participant chooses one face-down card. The card reveals one unique number from 1 to 14.
5. When all 14 people finish, the admin starts Round 2.
6. Round 2 is enforced in Round-1 number order: #1 first, then #2, and so on.
7. Round 2 contains 14 hidden cards: 8 successful TV cards and 6 unsuccessful cards.
8. Successful cards use these TV serials: 263E, 405M, 402L, 067B, 538F, 221K, 324M, 4007.
9. Every draw is written to an admin audit log.

## Run locally

Requires Python 3.10+.

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

Set environment variables before running.

### Windows PowerShell
```powershell
$env:ADMIN_PASSWORD="YourStrongPassword"
$env:SECRET_KEY="a-long-random-secret-string"
python app.py
```

### macOS/Linux
```bash
export ADMIN_PASSWORD="YourStrongPassword"
export SECRET_KEY="a-long-random-secret-string"
python app.py
```

Open: http://127.0.0.1:5000

Admin: http://127.0.0.1:5000/admin

If `ADMIN_PASSWORD` is not set, the development fallback is `ChangeMe123!`. Change it before real use.

## Use on the same Wi-Fi

Run `python app.py` on the host computer. Find that computer's LAN IP (for example, 192.168.1.20), then participants connected to the same network can open:

`http://192.168.1.20:5000`

The private participant links shown on the admin dashboard will use the host/domain from which you open the admin page.

## Put it on the internet

Deploy this folder to a Python hosting provider such as Railway or Render.

Recommended production configuration:

- Start command: `gunicorn app:app`
- `ADMIN_PASSWORD`: strong unique password
- `SECRET_KEY`: long random value
- `DATABASE_URL`: managed PostgreSQL connection string

Using PostgreSQL is recommended for a real multi-device online ballot because it gives better concurrency and persistent storage than a temporary SQLite filesystem on many hosting services.

## Fairness notes

- Round 1 is shuffled server-side using Python's `SystemRandom` before the ballot opens.
- Round 2 is also shuffled server-side before the ballot opens.
- Participants only see face-down positions, not the hidden payloads.
- Claimed cards cannot be selected again.
- Round 2 order is enforced by the server, not by the participant's browser.
- The audit log records each completed draw.

## Important operational rule

Do not reset or recreate the ballot after participants begin drawing. Once the ballot starts, use the same database until completion.
