# Compatibility (T-06)

Device matrix for NFR-COMP (Android 10+, 4 GB RAM, ~200 MB install, screens 4.7–6.7 in)
and the display part of NFR-UX (light and dark mode). Checked on 2026-12-06 on the
Android emulator with Expo Go 58.0.6, app code of `app/M-20-offline-mode` (`e5a4e83`, which
contains M-25, M-26, M-27, the report export and M-20), against the local backend from
`docker compose`.

## Results

| # | Device | Android (API) | Screen | Theme | Font | Result |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Emulator "Medium Phone", 2 GB RAM | 16 (36) | 6.3 in class, 1080×2400, 420 dpi | light | 100 % | **PASS** |
| 2 | Same emulator, display overridden | 16 (36) | 4.7 in class, 720×1280, 320 dpi | light | 100 % | **PASS** |
| 3 | Same as 2 | 16 (36) | 4.7 in class, 720×1280, 320 dpi | dark | 100 % | **PASS** |
| 4 | Same as 2 | 16 (36) | 4.7 in class, 720×1280, 320 dpi | light | 130 % | **PASS** |
| 5 | Same emulator, display overridden | 16 (36) | 6.7 in class, 1440×3120, 560 dpi | light | 100 % | **PASS** |
| 6 | Android 10 device or emulator | 10 (29) | any | light, dark | 100 % | not run (see "Still to run") |
| 7 | Real phone of a team member | to fill | to fill | light, dark | 100 % | not run (see "Still to run") |

The sizes are set with `adb shell wm size` and `wm density`, so rows 2–5 are the same
emulator with a smaller or larger display. They check the layout at the 4.7 in and 6.7 in
ends of NFR-COMP; they do not check a different vendor skin or slower hardware.

### Screens checked in every row 1–5

Home, Training (active plan), Workout (logging sets), Diet (active plan), Food log, Log
meal, Scan meal, Statistics, Body metrics, Settings, Reports, Exercise library, Food
library. The screen list and routes are in [`screen_inventory.md`](screen_inventory.md)
(D-09).

A screen passes when:

- no text is cut off or overlaps another element;
- every control can be reached (the screen scrolls when it is longer than the display);
- option groups wrap to the next line instead of running off the screen;
- charts, macro bars and their labels are readable;
- in dark mode, text and controls use the dark tokens (no light card on a dark background).

All 13 screens passed in all 5 rows. Observations:

- **4.7 in**: option groups (goal, level, days) wrap to two lines; buttons keep full width.
  Long screens (Settings, Body metrics, Reports) scroll; nothing is hidden behind the tab bar.
- **130 % font**: longer labels wrap to two lines; no text is cut off.
- **Dark mode**: follows the system setting (`userInterfaceStyle: automatic`); charts use
  the same series colour in both themes.
- **6.7 in**: content keeps the same width rules; nothing is stretched or misplaced.
- The round grey button at the top right in the screenshots is the Expo Go developer
  menu. It is not part of the app and does not show in a release build.

### Offline check (NFR-OFF, M-20) on row 1

With airplane mode on, Body metrics showed the "You are offline" banner, a new weigh-in
(67.8 kg) was saved on the phone ("1 change waiting") and shown in the chart. After
airplane mode was turned off, the banner disappeared within 15 s and the server had the
weigh-in (`body_metrics` row for 2026-12-06 with a `client_uuid`). The full offline test
is T-02.

## Static checks

| Requirement | Check | Result |
| --- | --- | --- |
| Android 10+ | Expo SDK 58 / React Native 0.88 build with `minSdkVersion` 24 (Android 7.0) by default; `app.json` does not raise it | PASS: Android 10 (API 29) is inside the supported range |
| 4 GB RAM | The emulator in rows 1–5 has 2 GB RAM; every screen opened without a crash or a reload | PASS (on the emulator) |
| ~200 MB install | Size of the release build | measured in M-21 (Z-02 release build), not here |
| Screens 4.7–6.7 in | Rows 2–5 | PASS |
| Portrait | `app.json` sets `orientation: portrait` | Landscape is not supported by design |
| Light and dark mode | Rows 1–5; colours come only from `src/theme/tokens.ts` | PASS |

## Still to run

These rows need hardware or a system image this machine does not have. Fill the table
above with the result.

**Row 6, Android 10 (API 29).** Either a phone with Android 10, or an emulator:

1. In Android Studio, Device Manager → Create device → any phone → system image
   "Q" (API 29, Google APIs) → Finish.
2. Start it, install Expo Go (an Expo Go build that supports SDK 58), and run the app
   (`cd mobile && npx expo start`, then `adb reverse tcp:8081 tcp:8081` and open
   `exp://127.0.0.1:8081`).
3. Open the 13 screens above in light mode, then switch to dark mode
   (Settings → Display → Dark theme) and open them again.
4. Write PASS or the screen and the problem in row 6.

**Row 7, a real phone.** Install Expo Go (or the Z-02 release build), set
`EXPO_PUBLIC_API_URL` in `mobile/.env` to the computer's LAN address, open the 13 screens in
light and dark mode, and turn on airplane mode once to repeat the offline check. Write the
phone model, Android version, screen size and the result in row 7.

## How the emulator rows were run

```sh
adb shell wm size 720x1280 && adb shell wm density 320     # row 2 (row 5: 1440x3120, 560)
adb shell cmd uimode night yes                             # row 3
adb shell settings put system font_scale 1.3               # row 4
adb shell wm size reset && adb shell wm density reset      # back to row 1
adb shell cmd uimode night no && adb shell settings put system font_scale 1.0
```

Each screen was opened with a deep link (`exp://127.0.0.1:8081/--/<route>`) and a
screenshot was taken with `adb exec-out screencap -p`. The test account had an active
3-day training plan, a 4-meal diet plan, six weigh-ins and one logged meal, so every
screen showed data, not only its empty state.
