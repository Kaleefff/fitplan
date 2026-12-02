# FitPlan Pro

Mobile application for training and nutrition planning (engineering thesis, Lublin University of Technology).

## Features

- Generated training and diet plans from the profile and goal, with schedules and reminders (FR-P1–P9; [algorithms.md](docs/instructions/algorithms.md) 1–5).
- Own training plans, own daily targets and diet plans, and structural edits of any draft or active plan (FR-P11, P12, P16; algorithms.md 13.1–13.3; [api-rules.md](docs/instructions/api-rules.md) "Own plans"; D28).
- Own exercises (FR-P10, D26) and own foods, with a quick add of one-off products to a meal log; the food database includes common sports supplements (FR-P13–P15; algorithms.md 13.4, 13.5; api-rules.md "Own foods"; D29).
- AI meal recognition from a photo, reviewed and corrected before it is saved (FR-N1–N4; algorithms.md 11; D25).
- Adaptation and progression of the plan from logged workouts (FR-A1–A5; algorithms.md 6).
- Analytics, goal prediction and periodic reports (FR-R1–R6; algorithms.md 7–9).
- Offline logging of workouts, meals and body metrics with sync (NFR-OFF; api-rules.md "Sync"; D10, D27).

The API serves all of these ([docs/api/openapi.yaml](docs/api/openapi.yaml)). The app screens for own plans and own foods (M-25–M-27) and the offline mode (M-20) are in progress; see [tasks.md](docs/instructions/tasks.md). Requirement IDs are in [requirements.md](docs/instructions/requirements.md), decisions in [decisions.md](docs/instructions/decisions.md).

## Structure

- `backend/` – FastAPI application
- `database/` – PostgreSQL schema, MongoDB init, seed data
- `mobile/` – React Native (Expo) application
- `docs/instructions/` – requirements, decisions, algorithms, API rules, tasks, setup

## Getting started

`cp .env.example .env`, set passwords, `docker compose up -d`. Details and troubleshooting: [docs/instructions/setup.md](docs/instructions/setup.md).

## Workflow

Rules for people and agents are in [CLAUDE.md](CLAUDE.md); the work plan is [docs/instructions/tasks.md](docs/instructions/tasks.md).
