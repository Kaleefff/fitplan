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
screen readers, so they need no test ids. Maestro matches text as a regular expression over the
whole label and ignores case: "Create account" also finds the title "Create Account", so such taps
add `below:` or `index:`. The photo picker of `meal-scan` is the system's; its selector is the
Android 14+ photo picker (photos named "Photo taken on …") and may differ on other versions.

## Last run

2026-12-08: 6 of 6 flows passed in 13 min 32 s with Maestro 2.13.0 on an Android 16 (API 36)
emulator, 6.3 in, 1080 × 2400, 420 dpi, debug build of `main` (9698d93) against the local
docker-compose backend with the reference and demo data.

## Known build problems (Windows)

- Maestro needs Java 17 or newer in `JAVA_HOME`.
- The native build fails on paths longer than 260 characters (`ninja: error: mkdir … No such
  file or directory` in `react-native-worklets`). Build from a short folder (for example a copy
  of `mobile/` in a folder such as `C:/fp`); `subst` does not help, because Node resolves the real path.
- `expo-sqlite` 58.0.18 comes as a prebuilt package that does not match `expo-modules-core`
  58.0.22: the app starts with "Cannot find native module 'ExpoSQLite'" and logcat shows
  `NoSuchMethodError … SharedObjectRegistry.register`. Building it from source fixes it:
  `"expo": { "autolinking": { "android": { "buildFromSource": ["expo-sqlite"] } } }` in
  `package.json`. Expo Go is not affected.
