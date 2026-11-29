# Maestro flows (M-22)

End-to-end flows on a real Android device or emulator, against the local backend:

| Flow | What it checks |
| --- | --- |
| `registration-profile` | Create an account, fill the profile wizard, land on Home (FR-U1, U6, U7) |
| `training-plan` | Generate a training plan and accept it (FR-P1, P3, P7) |
| `workout-logging` | Log the first workout with RPE 9 and save it (FR-A2, A4) |
| `food-log` | Accept a diet plan, log a planned meal with hunger, add a suggestion (FR-A3, N5) |
| `meal-scan` | Scan a meal photo, correct grams, save it (FR-N1–N4) |
| `analytics` | Stats of a demo account and a weekly report (FR-R1–R5) |

The flows run in this order and share the account made by the first one; `analytics` signs in
with a demo account instead.

## Before the run

1. Backend with data: `docker compose up -d`, then in `backend/`
   `uv run alembic upgrade head`, `uv run python -m app.db.seed` and, for `analytics`,
   `uv run python -m app.db.demo_seed` (password `demo12345`).
2. `meal-scan` needs `GEMINI_API_KEY` in the root `.env` and a photo of a meal saved as
   `.maestro/media/meal.jpg`. It is not in the repository; skip the flow without one.
3. A development build of the app on the device, so the flows can start it by its id
   `pl.pollub.fitplan` (Expo Go has another id):
   `npx expo run:android` with `EXPO_PUBLIC_API_URL` in `mobile/.env` pointing to the backend
   (`http://10.0.2.2:8000/api/v1` on the emulator, the computer's LAN address on a phone).
4. [Install Maestro](https://docs.maestro.dev/getting-started/installing-maestro).

## Run

From `mobile/`:

```
maestro test .maestro              # all flows, in the order of config.yaml
maestro test .maestro/flows/food-log.yaml
```

The flows find elements by the text and the accessibility labels the screens already have for
screen readers, so they need no test ids. The photo picker of `meal-scan` is the system's; its
selector is the Android 13+ photo picker and may differ on other versions.
