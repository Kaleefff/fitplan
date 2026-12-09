# Screen inventory (D-09)

The screens of the mobile app as built, the navigation between them, wireframes of the screens
that have no mockup in chapter 7 of the thesis, the light and dark tokens and the validation
rules the app mirrors from the API.

Source: `mobile/src/app/` on `app/M-20-offline-mode` (stage 6 and offline mode included; that code
reaches `main` with the PR that lands PRs #141–#144). Routes are Expo Router files; a route like
`/food-log` is `mobile/src/app/food-log.tsx`.

## Navigation map

The root stack has three guarded groups (M-03): signed out, profile missing, signed in. Each group
exists only in its state, so a user never reaches a screen of another state.

```mermaid
flowchart LR
  subgraph signedOut[Signed out]
    signIn[Sign in] --> signUp[Sign up]
    signUp --> signIn
    signIn --> forgot[Forgot password]
    forgot --> reset[New password]
    reset --> signIn
  end
  subgraph needsProfile[Profile missing]
    onboarding[Set up your profile]
  end
  subgraph signedIn[Signed in: tabs]
    home[Home]
    training[Training]
    scan[Scan]
    diet[Diet]
    stats[Stats]
  end
  signIn -- no profile --> onboarding
  signIn -- profile --> home
  onboarding --> home

  home --> bodyMetrics[Body metrics]
  home --> foodLog[Food log]
  home -. quick actions .-> training & scan & diet & stats

  training --> workout[Workout]
  training --> planSession[Training day]
  training --> planBuilder[Build your plan]
  training --> exercises[Exercise library]
  training --> exercise[Exercise]
  workout --> exercise
  exercises --> exercise
  exercises --> exerciseForm[My exercise]
  exercise --> exerciseForm

  scan --> foodLog
  diet --> foodLog
  diet --> foods[Food database]
  diet --> dietTargets[Your own targets]
  diet --> dietDay[Meals of the day]
  diet --> excluded[Excluded foods]
  foods --> foodForm[Your own food]
  foods --> excluded
  foodLog --> logMeal[Log a meal]

  stats --> bodyMetrics
  stats --> reports[Reports]
  reports --> report[Report]

  gear((Settings gear)) --> settings[Settings]
  settings --> editProfile[Edit profile]
  settings --> reminders[Reminders]
  settings --> changeEmail[Change email]
  settings --> changePassword[Change password]
  settings --> deleteAccount[Delete account]
  editProfile --> excluded
```

The settings gear is in the header of every tab. `/reset-password` is outside the groups: the
mailed link opens it in every state (M-05).

## Screens

| Route | Title | What it does | Requirements |
| --- | --- | --- | --- |
| `/sign-in` | Sign in | Email and password; links to sign up and forgot password | FR-U2 |
| `/sign-up` | Sign up | Name, surname, email, password twice | FR-U1 |
| `/forgot-password` | Forgot Password | Sends the reset email; "Enter the code from the email" | FR-U3 |
| `/reset-password` | New Password | Code, new password twice | FR-U3 |
| `/onboarding` | Set Up Your Profile | Wizard: body data, PAL, goal, experience, equipment, injuries, allergies | FR-U6, U7 |
| `/` (tab) | Home | Daily targets, own-plan card, quick actions, links to body metrics and food log | FR-P4, P5 |
| `/training` (tab) | Training Plan | Generate or build a plan, review and accept, next workout, edit days, swap exercises, schedule | FR-P1–P3, P7, P11, P16, A1, P9 |
| `/workout` | Workout | Sets with reps, weight, done and optional RPE; rest timer; overall RPE; plan changes and records | FR-A2, A4, A5 |
| `/plan-session` | Training Day | Edit one day of a plan: name, weekday, exercises with sets, reps, rest, weight | FR-P11, P16 |
| `/plan-builder` | Build Your Plan | Own training plan from scratch | FR-P11 |
| `/exercises` | Exercise Library | Search, filter by muscle group and difficulty, pagination, own exercises | FR-P8, P10 |
| `/exercise/[id]` | Exercise | Instructions, muscles, equipment; edit or delete an own exercise | FR-P8, P10 |
| `/exercise-form` | My Exercise | Add or edit an own exercise | FR-P10 |
| `/scan` (tab) | AI Food Scanner | Photo from camera or gallery, review products and grams, allergy warning, save | FR-N1–N4 |
| `/diet` (tab) | Diet Plan | Generate a plan or set own targets, review and accept, meals of the week, suggestions | FR-P4–P7, P12, P16, N5 |
| `/diet-targets` | Your Own Targets | Plan name and daily targets; macros automatic or own | FR-P12 |
| `/diet-day` | Meals of the Day | Replace the meals of one day of the plan | FR-P12, P16 |
| `/foods` | Food Database | Search, filter by category, "My foods", exclude a food from plans | FR-P8, P13 |
| `/food-form` | Your Own Food | Own food per 100 g or per serving, flags, allergens | FR-P13 |
| `/excluded-foods` | Excluded Foods | Foods the diet generator leaves out | FR-P6 |
| `/food-log` | Food Log | Meals of a day, totals against targets, suggestions, delete a meal | FR-A3, N5 |
| `/log-meal` | Log a Meal | Planned meal, foods, one-off products, hunger before and after | FR-A3, P14 |
| `/stats` (tab) | Analytics | Summary, compliance, charts, goal prediction, "not enough data" | FR-R2–R5 |
| `/body-metrics` | Body Metrics | Add, change and delete a measurement; history; weight chart | FR-R1 data |
| `/reports` | Reports | Generate a weekly or monthly report; list of reports | FR-R1, R5 |
| `/report/[id]` | Report | Figures of a report; export to PDF or CSV | FR-R1, R6 |
| `/settings` | Settings | Profile, reminders, appearance, account, delete account | FR-U4–U6 |
| `/edit-profile` | Edit Profile | The profile fields of the wizard, injuries, allergies | FR-U6, U7 |
| `/reminders` | Reminders | Reminders suggested from the plans; time and message; on or off | FR-P9 |
| `/change-email` | Change Email | New email and current password | FR-U4 |
| `/change-password` | Change Password | Current and new password | FR-U4 |
| `/delete-account` | Delete Account | Password confirmation, then everything is removed | FR-U5 |

## Requirements with a UI part

Every FR with a UI part has a screen. Requirements without a row are server-side or data only:
FR-P2 (generator acceptance, shown as the plan the user reviews), FR-P15 (supplements are rows of
the food database).

| Requirement | Screen |
| --- | --- |
| FR-U1, U2, U3 | Sign up, Sign in, Forgot password, New password |
| FR-U4, U5 | Settings, Change email, Change password, Delete account |
| FR-U6, U7 | Set up your profile, Edit profile (field messages per invalid value) |
| FR-U8 | *Stretch, not built* |
| FR-P1, P3, P7 | Training tab (generate form, "no suitable exercise" message with other goal or equipment) |
| FR-P4, P5 | Home and Diet tab (daily target card) |
| FR-P6, P7 | Diet tab, Excluded foods |
| FR-P8 | Exercise library, Exercise, Food database |
| FR-P9 | Training tab (schedule), Reminders |
| FR-P10 | Exercise library, My exercise |
| FR-P11 | Build your plan, Training day |
| FR-P12 | Your own targets, Meals of the day |
| FR-P13 | Food database ("My foods"), Your own food |
| FR-P14 | Log a meal ("Add a one-off product", "Save as my food") |
| FR-P16 | Training tab ("Edit this day", "Add a training day"), Training day, Meals of the day |
| FR-A1 | Training tab (exercise editor: alternatives) |
| FR-A2, A4, A5 | Workout (RPE, sets not ticked, plan changes after saving) |
| FR-A3 | Log a meal, Scan review (hunger before and after), Food log |
| FR-N1–N4 | Scan tab and its review |
| FR-N5 | Diet tab and Food log (suggestions card) |
| FR-R1, R5 | Reports, Report, Body metrics |
| FR-R2, R3, R4 | Analytics tab |
| FR-R6 | Report (export card) |
| FR-R7 | *Stretch, not built in the app* (no push token registration) |
| NFR-OFF | Offline banner on every screen, see "Offline states" |

## Wireframes of screens without a mockup in chapter 7

Low-fidelity, as built. `[Button]` is a button, `( )` a radio, `[ ]` a checkbox, `____` a field.
Every screen scrolls; the offline banner, when shown, is the first block under the header.

### Forgot password and new password (FR-U3)

```
+--------------------------------+   +--------------------------------+
| Forgot Password                |   | New Password                   |
|--------------------------------|   |--------------------------------|
| We send you a link to choose   |   | Choose a new password for your |
| a new password.                |   | account.                       |
| Email ______________________   |   | Code from the email ________   |
| [Send reset link]              |   | New password ______________    |
|                                |   | Repeat the new password ____   |
| -- after sending --            |   | [Save new password]            |
| [Enter the code from the email]|   | [Ask for a new link]           |
| [Send the link again]          |   | -- after saving --             |
| [Back to sign in]              |   | Password changed  [Sign in]    |
+--------------------------------+   +--------------------------------+
```

### Settings (FR-U4–U6)

```
+--------------------------------+
| Settings                       |
|--------------------------------|
| Profile                        |
|  Your body data, goal, ...     |
|  [Edit profile]                |
| Reminders     [Reminders]      |
| Appearance                     |
|  ( ) System ( ) Light ( ) Dark |
| Account                        |
|  Ola Nowak · ola@example.com   |
|  [Change email]                |
|  [Change password]             |
|  [Sign out]                    |
| Delete account                 |
|  [Delete account] (red)        |
+--------------------------------+
```

Sign out with changes made offline and not sent opens a dialog: "N changes made offline are not
sent yet ..." with [Sign out anyway] and [Stay signed in] (M-20).

### Libraries (FR-P8, P10, P13)

```
+--------------------------------+   +--------------------------------+
| Exercise Library               |   | Food Database                  |
|--------------------------------|   |--------------------------------|
| [Add your own exercise]        |   | [Add your own food]            |
| Show (•)All exercises ( )My    |   | Show ( ) All foods ( ) My foods|
| Find an exercise  squat_____   |   | Find a food  rice__________    |
| Muscle group [ v ]             |   | Category [ v ]                 |
| Difficulty All/Beginner/...    |   | Rice, white  130 kcal /100 g > |
| Barbell back squat   legs   >  |   | Rice cakes   387 kcal  My food>|
| Goblet squat  [Mine]  legs  >  |   |  -- a food opened in a dialog--|
| ...                            |   |  [Edit or delete] (own food)   |
| [Load more]                    |   |  [Exclude from my diet plans]  |
+--------------------------------+   | [Load more]                    |
                                     +--------------------------------+
```

### Workout session (FR-A2, A4, A5)

```
+--------------------------------+
| Workout                        |
|--------------------------------|
| Full Body A                    |
| Tick each set when you finish. |
| Barbell back squat         (i) |
| Planned 3 × 10 · 60 kg · 120 s |
|  Set 1  Reps 10  kg 60  RPE - [✓]
|  Set 2  Reps 10  kg 60  RPE - [ ]
|  [+ Add set] [Remove last set] |
| ...                            |
| How hard was the workout? (RPE)|
| (1)(2)(3)(4)(5)(6)(7)(8)(9)(10)|
| 1 set is not ticked and will be|
| saved as not completed.        |
| [Save workout]                 |
|================================|
| Rest 1:45            [Skip]    |  <- rest bar after a ticked set
+--------------------------------+
```

After saving online: "Workout saved", "Changes to your plan" with the reason of each change,
"New personal records". Saved offline: "Workout saved on this phone", the plan stays the same.

### Recognition review (FR-N1–N4)

```
+--------------------------------+   +--------------------------------+
| AI Food Scanner                |   | Review (same tab)              |
|--------------------------------|   |--------------------------------|
| Scan your meal                 |   | ! Allergy warning: peanuts     |
| Meal ( )Breakfast ( )Lunch ... |   | Products                       |
| [Take a photo]                 |   |  Chicken breast   150 g  >     |
| [Choose from gallery]          |   |  Rice, white      200 g  >     |
| -- while sending --            |   |  [Add a product]               |
| (spinner) [Cancel]             |   | Hunger (optional)  before/after|
| -- on failure --               |   | [Save meal]                    |
| The photo could not be analysed|   | [Discard]                      |
| [Try again]                    |   | -- saved --                    |
+--------------------------------+   | Meal saved [Scan another meal] |
                                     | [Open food log]                |
                                     +--------------------------------+
```

A product opens a dialog with its grams, [Save grams], [Remove] and [Cancel]. An unconfirmed scan
is kept on the phone, so it opens again after the app was closed.

### Body metrics (FR-R1 data)

```
+--------------------------------+
| Body Metrics                   |
|--------------------------------|
| Add a measurement              |
| Date 2026-12-06 (YYYY-MM-DD)   |
| Weight ____ kg                 |
| [Add other measurements        |
|  (optional)] waist, hips,      |
|  chest, biceps, thigh, calf    |
|  (cm), fat (%)                 |
| [Save measurement]             |
| Weight  ~~~~~/\~~~~ (chart)    |
| History                        |
|  6 Dec 2026        80.5 kg     |
|  Waist 82 cm · Fat 18 %        |
|  [Change] [Delete]             |
| [Show all 42 measurements]     |
+--------------------------------+
```

### Reports (FR-R1, R5, R6)

```
+--------------------------------+   +--------------------------------+
| Reports                        |   | Report                         |
|--------------------------------|   |--------------------------------|
| New report                     |   | 1–7 Dec 2026, weekly           |
| Period ( )Week ( )Month        |   | Weight change      -0.6 kg     |
| First day ____  Last day ____  |   | Workouts done      3           |
| [Generate report]              |   | Workout plan done  75 %        |
| Your reports                   |   | Diet days on target 5          |
|  1–7 Dec 2026  weekly       >  |   | Average calories   2140 kcal   |
|  Nov 2026      monthly      >  |   | Tonnage            8450 kg     |
| No reports yet. Generate your  |   | Key lifts  squat 60 → 65 kg    |
| first one above. (when empty)  |   | Export                         |
| [Show more reports]            |   | [Export as PDF] [Export as CSV]|
+--------------------------------+   +--------------------------------+
```

With less than 7 days of data the report says there is not enough data (FR-R5); an irregular
goal prediction says "Irregular data: the date is only a rough guess." The figures in the
wireframe are examples.

## Offline states (NFR-OFF, M-20)

The banner is the first block of every screen while a user is signed in.

| State | Banner | Behaviour |
| --- | --- | --- |
| Online, everything sent | none | Normal |
| No connection on the phone | "You are offline" + what works offline; "N changes waiting" | Logs are saved on the phone and queued; plans, account, targets, next workout, plan exercises and kept foods are read from the phone |
| Phone online, server out of reach | "Cannot reach the server" + the same text | As offline; the app tries again every 30 s |
| Changes not sent, online | "N changes not sent yet" / "Sending N changes…" | A sync run (push, then pull) is going on or comes next |
| The server did not take a change | One line per change and [OK] | Conflict: the server's version is kept. Rejected: the change is dropped, with the server's reason |
| Online-only action while offline | No extra banner | The action's message: "You are offline. This needs the internet; ..." (food search falls back to the kept foods) |
| Launch without a server | Splash, then the app with the kept account | Without a kept account: "Cannot connect" with [Try again] and [Sign out] |
| Workout saved offline | — | "Workout saved on this phone": sent later, records count, the plan is not adapted |
| Measurement saved offline | — | "Saved the measurement of … on this phone. It is sent when you are back online." |

## Light and dark tokens

From `mobile/src/theme/tokens.ts`. The theme follows the phone unless the user picks Light or Dark
in Settings; the choice is kept on the phone (M-23).

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| background | `#F9FAFB` | `#0F172A` | Screen |
| surface | `#FFFFFF` | `#1E293B` | Cards, fields, banner |
| surfaceAlt | `#F3F4F6` | `#273449` | Secondary areas |
| border | `#E5E7EB` | `#334155` | Card and field borders |
| text | `#111827` | `#F1F5F9` | Main text |
| textMuted | `#4B5563` | `#94A3B8` | Captions, hints |
| primary | `#2563EB` | `#60A5FA` | Buttons, links, selection |
| onPrimary | `#FFFFFF` | `#0F172A` | Text on primary |
| success | `#16A34A` | `#4ADE80` | Done sets, logged meals |
| warning | `#D97706` | `#FBBF24` | Injury and allergy flags, offline banner |
| danger | `#DC2626` | `#F87171` | Errors, delete |
| training / trainingTint | `#2563EB` / `#EFF6FF` | `#60A5FA` / 16 % | Training module |
| diet / dietTint | `#16A34A` / `#F0FDF4` | `#4ADE80` / 16 % | Diet module |
| scanner / scannerTint | `#9333EA` / `#FAF5FF` | `#C084FC` / 16 % | Scanner module |
| analytics / analyticsTint | `#EA580C` / `#FFF7ED` | `#FB923C` / 16 % | Analytics module |
| kcal, protein, carbs, fat | `#2563EB`, `#9333EA`, `#C2410C`, `#A16207` | `#60A5FA`, `#C084FC`, `#FB923C`, `#FACC15` | Macro values and bars |
| chartAnalytics, chartKcal | `#EA580C`, `#2563EB` | `#EA580C`, `#3B82F6` | Chart marks |

Spacing 4 / 8 / 12 / 16 / 24 / 32; radius 8 / 12 / 16 / pill; type scale caption 12, body 14,
bodyLarge 16, title 18, headline 22, display 28; touch targets at least 48 × 48.

## Validation rules mirrored from the API

The app checks these before sending, with one message per field; the server still validates
everything and its 422 field messages are shown at the same fields.

| Form | Rule | Source |
| --- | --- | --- |
| Sign up, change password, new password | Email at most 100 characters and valid; name and surname 1–100; password 8–72 UTF-8 bytes with a letter and a digit | `RegisterRequest`, `Password`; `auth/validation.ts` |
| Profile (wizard, edit) | Age 16–100 whole; weight 30–300 kg; height 120–250 cm whole; target weight 30–300 kg | FR-U7; `profile/validation.ts` |
| Body metrics | Date YYYY-MM-DD, not in the future; weight 30–300 kg; circumferences above 0, at most 999.99 cm; fat 0–100 % | `BodyMetricsInput`; `body/body-api.ts` |
| Workout | Reps whole; weight 0–999.99 kg (empty = body weight); set RPE 1–10; overall RPE required | `WorkoutInput`; `workout/workout-form.ts` |
| Own training plan, training day, exercise edit | Plan name at most 45; day name at most 30; a weekday; 1–15 exercises; sets 1–10; reps 1–100; rest 0–600 s; weight 0–999.99 | algorithms.md 0 "Own plans"; `training/day-form.ts` |
| Own exercise | Name 1–100; main muscle group required; at most 9 secondary groups; texts at most 2000 | `CustomExerciseInput`; `exercises/custom-exercise.ts` |
| Own targets and meals | Plan name at most 45; 1000–6000 kcal; macros at most 600 g; meal time HH:MM; 1–10 foods per meal; 1–2000 g | algorithms.md 13.2; `diet/own-diet.ts` |
| Own food | Name 1–150; at most 900 kcal and 100 g per macro per 100 g (after the per-serving conversion); macros together at most 100 g; serving 1–2000 g; vegan implies vegetarian; at most 500 own foods | algorithms.md 13.4; `foods/own-food.ts` |
| One-off product | Name 1–150; grams 0.1–5000 (optional); kcal 0–5000; macros 0–500; at most 20 per meal; "save as my food" needs 1–2000 g | algorithms.md 13.5; `foods/own-food.ts` |
| Log a meal, scan review | At least one food or product; grams above 0, at most 99999.9, 1 decimal; date today or earlier | `NutritionLogInput`; `nutrition/meal-form.ts`, `scanner/review-form.ts` |
| Reminders | At most 50; message at most 250 characters; time HH:MM | `PUT /reminders`; `reminders/reminders-api.ts` |
