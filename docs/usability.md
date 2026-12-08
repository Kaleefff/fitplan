# Usability (T-07)

Usability evaluation for NFR-UX (main functions visible on screen, Nielsen's heuristics,
light and dark mode). It has three parts:

1. a heuristic review against Nielsen's 10 heuristics (done, below);
2. sessions with 3 users on four tasks (plan and forms below; **results to fill in**);
3. the SUS questionnaire after the sessions (form and scoring below; **results to fill in**).

T-07 is done when every severity 1–2 finding is fixed or accepted by the team (tasks.md).

## Severity scale

| Severity | Meaning |
| --- | --- |
| 1 Critical | The user cannot finish a main task, or loses data without a warning they can act on |
| 2 Major | The user finishes the task only with difficulty, a detour or help |
| 3 Minor | Slows the user down or annoys, but the task is finished without help |
| 4 Cosmetic | Fix if there is time |

## 1. Heuristic review

**Method.** One reviewer (the APP agent, Claude, supervised by Oleksandr) went through
every screen in [`screen_inventory.md`](screen_inventory.md) (D-09) on 2026-12-06: in the
code of `app/M-20-offline-mode` (`e5a4e83`) and on the Android emulator with a test account
that had plans, logs and weigh-ins (the screenshots of T-06, [`compatibility.md`](compatibility.md)).
Nielsen recommends 3–5 reviewers; this is one, so the sessions in part 2 are the main
check. A second human reviewer can add findings to the table with their initials.

### Findings

| ID | Screen | Heuristic | Finding | Severity | Proposed fix | Status |
| --- | --- | --- | --- | --- | --- | --- |
| U1 | Workout | H3 User control and freedom, H5 Error prevention | The ticked sets, reps, weights and RPE are kept only while the screen is open. The header back arrow, the Android back gesture and "Back to plan" close it without a question, and everything entered is lost. A workout takes 45–90 min, so one wrong gesture loses the whole log. | 2 | Ask before leaving when something was entered ("Leave the workout? The sets you ticked are not saved."), with `usePreventRemove` from React Navigation. Optionally keep the draft on the phone (the M-20 local store) so it survives a closed app. | fixed (PR #152) |
| U2 | Whole app | H2 Match between system and the real world | Every text is in English. The users of the thesis are Polish; an English-only interface makes words like "RPE", "Compliance", "One-off food" harder. No requirement names the language. | 2 if participants do not read English well, else 3 (confirm in part 2) | Team decision: accept English for the thesis, or translate the UI (i18n, e.g. `i18n-js` with the strings moved out of the screens; a larger task). | to decide |
| U3 | Body metrics, Reports (custom period) | H5 Error prevention, H7 Flexibility and efficiency | Dates are typed as text in the form YYYY-MM-DD. The app explains the format and checks it, but typing a date on a phone keyboard is slow and easy to get wrong; a calendar is the usual control. Body metrics fills in today, and Reports offers fixed periods, so most users never type a date. | 3 | A date picker (`@react-native-community/datetimepicker`, a new dependency) opened from the field. | open |
| U4 | Food log | H3 User control and freedom | A logged meal cannot be changed. A wrong amount is fixed by deleting the meal and logging it again. The API supports it (`PATCH /nutrition-logs/{id}`), the app does not. | 3 | An "Edit" action on each logged meal that opens Log meal with its items. | open |
| U5 | Scan meal (review) | H6 Recognition rather than recall | Recognised food names come from the recognition model, and the user corrects the amount in grams. Estimating grams by eye is hard for most people. | 4 | Show the food's usual portion next to the grams (foods already have `default_portion_g`). | open |

### What already works (no finding)

| Heuristic | Evidence in the app |
| --- | --- |
| H1 Visibility of system status | Loading indicators on every list and button that waits; the offline banner says when the phone is offline and how many changes wait ("1 change waiting"); after a save a message says what happened ("Saved the measurement of 6 Dec 2026 on this phone. It is sent when you are back online."); the rest timer in the workout. |
| H2 Match with the real world | Units next to every number (kg, cm, g, kcal); meal types by name (Breakfast, Lunch…); periods as text ("1 Dec – 6 Dec"). |
| H3 User control and freedom | Deletes ask first ("Delete this meal?"); a generated plan that would replace an own plan asks first ("Replace your unsaved custom plan?"); a scan can be discarded; sign-out with unsent offline changes asks first. |
| H4 Consistency and standards | One set of components (`Button`, `TextField`, `OptionGroup`, `Card`, `Dialog`) and colours only from `src/theme/tokens.ts`; the same "Save" / "Delete" wording everywhere. |
| H5 Error prevention | Forms check limits before sending (ranges in `screen_inventory.md`, "Validation rules"); helpers under fields say the allowed values; option groups instead of free text where the values are fixed. |
| H6 Recognition rather than recall | Plans show the planned sets, reps and rest next to each exercise; the exercise info button opens how to do it; food and exercise search instead of IDs. |
| H7 Flexibility and efficiency | Logging a planned meal in one tap; suggestions on the food log; fixed report periods; the workout is prefilled with the planned reps and weights. |
| H8 Aesthetic and minimalist design | One main action per card; optional body measurements are hidden behind "Add other measurements (optional)". |
| H9 Help users recover from errors | The API error model is turned into sentences next to the field that is wrong; network errors say what to do ("Cannot connect…"); sync conflicts are listed in the banner until dismissed. |
| H10 Help and documentation | A help button explains the activity level (PAL) in the profile; the workout explains RPE under the question ("1 = very easy, 10 = maximum effort. Your plan gets lighter after 9 or 10.") and says that the RPE of a set is optional and the RPE of the whole workout is required; short descriptions at the top of each screen. |

Accessibility checked on the way: touch targets are at least 48 dp (`minTouchSize`, with
`hitSlop` on icons), 98 `accessibilityLabel`s in the screens, dark mode follows the system,
layouts hold at 130 % font (T-06).

## 2. User sessions

### Participants

Three people who did not build the app, ideally one who trains regularly, one who
rarely trains, and one who already logs food in another app. Note age, how often they
use a phone app for training or diet, and their English level (for U2). No names in this
document: P1, P2, P3.

### Setup

- The app on a phone (Expo Go or the Z-02 release build) connected to the test server.
- P1–P3 start with no account. The moderator gives an e-mail address to register with
  (`p1@example.com`…) and a printed photo of a meal for task 3 (or a real plate).
- One moderator reads the tasks and stays silent; one note-taker fills the table. The
  participant thinks aloud. A session takes 20–30 min.
- Before: consent to take notes (no recording of the face). After: the SUS form, then
  two open questions: "What was the hardest?" and "What would you change first?".

### Tasks

Read each task aloud as written; do not name buttons or screens.

| Task | Wording for the participant | Done when | Requirements |
| --- | --- | --- | --- |
| T1 Register and profile | "Create an account and tell the app about yourself: your age, weight, height, how active you are and what you want to achieve." | The profile is saved and Home shows the targets. | FR-U1, FR-U6, FR-U7 |
| T2 Generate a plan | "Get a training plan for three days a week, then a diet plan for the same goal. Check what your first workout will be." | Both active plans exist and the participant names the first workout's first exercise. | FR-P1, FR-P6, FR-P7 |
| T3 Scan a meal | "Take a photo of this meal, correct anything the app got wrong, and save it to today's food log." | The meal is in today's food log with the corrected items. | FR-N1–FR-N4 |
| T4 Read analytics | "Find how your weight changed over the last weeks and how many calories you ate yesterday compared with your target." | The participant says both answers. Give them the account of the test user with data for this task (the T-06 account). | FR-R1–FR-R3 |

### Measures per task

- Success: **S** done without help, **H** done with a hint from the moderator, **F** not done.
- Time in seconds from the end of reading the task to "done" (stop at 5 min = F).
- Errors: wrong screen opened, a form sent with an error, a wrong value saved.
- Quotes and observations: what the participant said or where they hesitated.

### Results (to fill in after the sessions)

Date of the sessions: ____ · App version (commit or build): ____ · Phone: ____

| Participant | T1 | T2 | T3 | T4 | SUS |
| --- | --- | --- | --- | --- | --- |
| P1 | S/H/F, __ s, __ errors | | | | |
| P2 | | | | | |
| P3 | | | | | |
| Mean / success rate | | | | | |

New findings from the sessions go into the findings table above (U6…), with the
participant who showed them (e.g. "P2, P3 in T3").

## 3. SUS questionnaire

The System Usability Scale (Brooke, 1996): ten statements, each answered from 1
(strongly disagree) to 5 (strongly agree). Give it right after the last task, before
discussing anything. The Polish column is for the participants; read or print that one.

| # | Statement (original) | Statement (Polish, for the participants) |
| --- | --- | --- |
| 1 | I think that I would like to use this system frequently. | Myślę, że chciałbym/chciałabym często korzystać z tej aplikacji. |
| 2 | I found the system unnecessarily complex. | Aplikacja wydała mi się niepotrzebnie skomplikowana. |
| 3 | I thought the system was easy to use. | Aplikacja była łatwa w użyciu. |
| 4 | I think that I would need the support of a technical person to be able to use this system. | Myślę, że do korzystania z tej aplikacji potrzebowałbym/potrzebowałabym pomocy osoby technicznej. |
| 5 | I found the various functions in this system were well integrated. | Różne funkcje aplikacji były dobrze ze sobą połączone. |
| 6 | I thought there was too much inconsistency in this system. | W aplikacji było zbyt wiele niespójności. |
| 7 | I would imagine that most people would learn to use this system very quickly. | Myślę, że większość osób bardzo szybko nauczyłaby się korzystać z tej aplikacji. |
| 8 | I found the system very cumbersome to use. | Korzystanie z aplikacji było bardzo uciążliwe. |
| 9 | I felt very confident using the system. | Czułem/czułam się pewnie, korzystając z aplikacji. |
| 10 | I needed to learn a lot of things before I could get going with this system. | Musiałem/musiałam nauczyć się wielu rzeczy, zanim zacząłem/zaczęłam korzystać z aplikacji. |

**Score.** For the odd statements (1, 3, 5, 7, 9) take the answer minus 1; for the even
statements (2, 4, 6, 8, 10) take 5 minus the answer. Add the ten values and multiply by
2.5. The score is 0–100.

Example: answers 4, 2, 4, 1, 4, 2, 5, 1, 4, 2 give (3+3+3+4+3+3+4+4+3+3) × 2.5 = 82.5.

**Reading.** A score of 68 is the average of published studies (Sauro, 2011); above 68 is
above average, above about 80 is good. With 3 participants report each score and the
mean, not a percentile.

| Participant | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | SUS |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| P1 | | | | | | | | | | | |
| P2 | | | | | | | | | | | |
| P3 | | | | | | | | | | | |
| Mean | | | | | | | | | | | |

## Decisions on the findings

Fill in when the team decides. T-07 is done when every severity 1–2 row has "fixed" (with
the PR) or "accepted" (with the reason).

| ID | Decision | PR or reason | Who, date |
| --- | --- | --- | --- |
| U1 | fixed | PR #152 (`app/T-07-workout-safety`): leaving an unsaved workout asks "Leave the workout?" (keep the sets on this phone, discard them, or stay); the sets are kept on the phone for 12 h and the Training tab offers "Continue workout". | merged 2026-12-06 |
| U2 | | | |
