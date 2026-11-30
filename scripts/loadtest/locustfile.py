"""T-04 load test (NFR-SCALE, NFR-PERF): one simulated user = one session of a load account.

Each simulated user takes the next account load-NNN@example.com (app/db/load_seed.py) and logs
in once in on_start, directly at LOGIN_HOST (http://backend:8000, behind no proxy limit). All
measured traffic goes to --host. Think time is 5 to 15 s between tasks, so 500 users act
like 500 app sessions, not a flood. The task weights follow docs/load_test.md "Method".

Tokens: the access token lives 15 min. It is refreshed after REFRESH_AFTER_S and after a
401. Locust runs one task at a time per user, so a refresh token is used once and replaced
by the rotated pair before the next request. Reusing a rotated token would trigger reuse
detection and revoke the family.

Every non-2xx answer is a failure (catch_response). The login and the profile read of
on_start go through a plain requests.Session, so they never enter the statistics. Logins
can still run after --reset-stats, because spawning ends before the last on_start does.
Run with --reset-stats, so the ramp is not in the results.

Environment: LOGIN_HOST, LOAD_USERS (accounts available, default 500), LOAD_PASSWORD,
LOAD_CA_CERT (CA file for an https --host; without it TLS verification is off for --host).
"""

import itertools
import os
import random
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from locust import HttpUser, between, task

API = "/api/v1"
LOGIN_HOST = os.environ.get("LOGIN_HOST", "http://backend:8000").rstrip("/")
LOAD_USERS = int(os.environ.get("LOAD_USERS", "500"))
PASSWORD = os.environ.get("LOAD_PASSWORD", "load12345")
REFRESH_AFTER_S = 12 * 60  # before the 15 min access token expires
ZONE = ZoneInfo("Europe/Warsaw")  # the load accounts' time zone (demo_seed.TIMEZONE)

PERIODS = ("week", "month", "3months")
METRICS = (
    "weight",
    "tonnage",
    "workouts_per_week",
    "calories",
    "workout_compliance",
    "diet_compliance",
)
FOOD_QUERIES = ("chicken", "rice", "egg", "milk", "apple", "bread", "oat", "cheese", "fish")
EXERCISE_QUERIES = ("press", "squat", "row", "curl", "", "")
MEAL_TYPES = ("breakfast", "lunch", "dinner", "snack")

_accounts = itertools.count(1)
_food_ids: set[int] = set()  # filled from the /foods answers, shared by every user


def today() -> str:
    return datetime.now(ZONE).date().isoformat()


class AppSession(HttpUser):
    wait_time = between(5, 15)

    # ------------------------------------------------------------ session

    def on_start(self) -> None:
        if self.host.startswith("https://"):
            self.client.verify = os.environ.get("LOAD_CA_CERT") or False
        number = (next(_accounts) - 1) % LOAD_USERS + 1
        self.email = f"load-{number:03d}@example.com"
        self.access = ""
        self.refresh_token = ""
        self.tokens_at = 0.0
        self.next_session: dict | None = None
        self.setup = requests.Session()  # unmeasured: login and profile only
        self._login()
        profile = self.setup.get(
            f"{LOGIN_HOST}{API}/users/me/profile",
            headers={"Authorization": f"Bearer {self.access}"},
            timeout=30,
        )
        profile.raise_for_status()
        self.profile = profile.json()

    def _store(self, pair: dict) -> None:
        self.access = pair["access_token"]
        self.refresh_token = pair["refresh_token"]
        self.tokens_at = time.monotonic()

    def _login(self) -> None:
        response = self.setup.post(
            f"{LOGIN_HOST}{API}/auth/login",
            json={"email": self.email, "password": PASSWORD},
            timeout=30,
        )
        if response.status_code != 200:  # an exception: shows in locust_exceptions.csv
            raise RuntimeError(f"login failed for {self.email}: {response.status_code}")
        self._store(response.json())

    def _refresh(self) -> None:
        token, self.refresh_token = self.refresh_token, ""  # never sent twice
        with self.client.post(
            f"{API}/auth/refresh",
            json={"refresh_token": token},
            name="/auth/refresh",
            catch_response=True,
        ) as response:
            if response.status_code == 200:
                self._store(response.json())
                return
            response.failure(f"refresh {response.status_code}")
        self._login()  # the family is gone or the token was refused: start a new one

    def _headers(self) -> dict[str, str]:
        if time.monotonic() - self.tokens_at > REFRESH_AFTER_S:
            self._refresh()
        return {"Authorization": f"Bearer {self.access}"}

    def _call(
        self,
        method: str,
        path: str,
        name: str,
        expected: int,
        json: dict | None = None,
        params: dict | None = None,
    ) -> dict | list | None:
        """One request; a 401 is a failure, then the tokens are refreshed for the next task."""
        with self.client.request(
            method,
            f"{API}{path}",
            name=name,
            json=json,
            params=params,
            headers=self._headers(),
            catch_response=True,
        ) as response:
            if response.status_code != expected:
                # status 0: no answer (connection error); requests' exception says which
                detail = response.text[:200] if response.text else repr(response.error)[:200]
                response.failure(f"{response.status_code} {detail}")
                if response.status_code == 401:
                    self.tokens_at = 0.0  # refresh before the next request
                return None
            return response.json() if response.content else None

    def _get(self, path: str, name: str | None = None, params: dict | None = None):
        return self._call("GET", path, name or path, 200, params=params)

    def _post(self, path: str, body: dict, name: str | None = None):
        return self._call("POST", path, name or path, 201, json=body)

    # ------------------------------------------------------------ reads

    @task(10)
    def next_session_(self) -> None:
        self.next_session = self._get("/sessions/next")

    @task(10)
    def daily_summary(self) -> None:
        self._get("/nutrition/daily-summary")

    @task(6)
    def active_training_plan(self) -> None:
        self._get("/training-plans/active")

    @task(6)
    def active_diet_plan(self) -> None:
        self._get("/diet-plans/active")

    @task(4)
    def analytics_summary(self) -> None:
        self._get("/analytics/summary", params={"period": random.choice(PERIODS)})

    @task(4)
    def analytics_chart(self) -> None:
        metric = random.choice(METRICS)
        self._get(
            f"/analytics/charts/{metric}",
            "/analytics/charts/{metric}",
            params={"period": random.choice(PERIODS)},
        )

    @task(4)
    def foods(self) -> None:
        self._foods()

    def _foods(self) -> None:
        page = self._get("/foods", "/foods?q=", params={"q": random.choice(FOOD_QUERIES)})
        if page and len(_food_ids) < 200:
            _food_ids.update(item["id"] for item in page["items"])

    @task(3)
    def suggestions(self) -> None:
        self._get("/nutrition/suggestions")

    @task(3)
    def exercises(self) -> None:
        query = random.choice(EXERCISE_QUERIES)
        self._get("/exercises", params={"q": query} if query else None)

    # ------------------------------------------------------------ writes

    @task(5)
    def nutrition_log(self) -> None:
        if not _food_ids:
            self._foods()
            if not _food_ids:
                return
        items = [
            {"food_item_id": food, "grams": random.choice((50, 80, 100, 150, 200))}
            for food in random.sample(
                sorted(_food_ids), k=min(len(_food_ids), random.randint(1, 3))
            )
        ]
        self._post(
            "/nutrition-logs",
            {
                "client_uuid": str(uuid.uuid4()),
                "log_date": today(),
                "meal_type": random.choice(MEAL_TYPES),
                "hunger_level_before": random.randint(3, 8),
                "hunger_level_after": random.randint(1, 4),
                "items": items,
            },
        )

    @task(2)
    def workout(self) -> None:
        if self.next_session is None:
            self.next_session = self._get("/sessions/next")
            if self.next_session is None:
                return
        session = self.next_session["session"]
        exercises = [
            {
                "exercise_id": e["exercise_id"],
                "session_exercise_id": e["id"],
                "sort_order": e["sort_order"],
                "sets": [
                    {
                        "set_number": n,
                        "reps": e["planned_reps"],
                        "weight": e["planned_weight"] or 0,
                        "completed": True,
                        "rpe": 7,
                    }
                    for n in range(1, e["planned_sets"] + 1)
                ],
            }
            for e in session["exercises"]
        ]
        if not exercises:
            return
        # every set done at RPE 7: no FR-A4 signal, so the plan stays as it is
        self._post(
            "/workouts",
            {
                "client_uuid": str(uuid.uuid4()),
                "training_session_id": session["id"],
                "log_date": today(),
                "rpe_rating": 7,
                "exercises": exercises,
            },
        )
        self.next_session = None  # the next session moves on

    @task(1)
    def body_metrics(self) -> None:
        weight = float(self.profile.get("current_weight") or 75.0)
        self._post(
            "/body-metrics",
            {
                "client_uuid": str(uuid.uuid4()),
                "measured_on": today(),
                "weight": round(weight + random.uniform(-0.3, 0.3), 1),
            },
        )

    @task(1)
    def generate_training_plan(self) -> None:
        # left as a draft; each generation replaces the previous draft
        self._post(
            "/training-plans/generate",
            {
                "goal": self.profile.get("goal", "general_fitness"),
                "num_training_days": random.choice((3, 4)),
                "experience_level": self.profile.get("experience_level", "intermediate"),
                "equipment": self.profile.get("equipment", "gym"),
            },
        )

    @task(1)
    def generate_diet_plan(self) -> None:
        self._post(
            "/diet-plans/generate",
            {"meals_per_day": random.choice((3, 4, 5)), "diet_type": "omnivore"},
        )
