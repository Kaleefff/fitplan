from fastapi import APIRouter

from app.api.v1 import (
    account,
    analytics,
    auth,
    body_metrics,
    diet_plans,
    health,
    library,
    nutrition,
    nutrition_logs,
    profile,
    recognition,
    reference,
    reports,
    schedule,
    sync,
    training_plans,
    workouts,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(nutrition.router)
api_router.include_router(workouts.router)
api_router.include_router(training_plans.router)
api_router.include_router(profile.router)
api_router.include_router(reference.router)
api_router.include_router(account.router)
api_router.include_router(training_plans.sessions_router)
api_router.include_router(training_plans.exercises_router)
api_router.include_router(body_metrics.router)
api_router.include_router(schedule.router)
api_router.include_router(diet_plans.router)
api_router.include_router(analytics.router)
api_router.include_router(library.router)
api_router.include_router(nutrition_logs.router)
api_router.include_router(reports.router)
api_router.include_router(recognition.router)
api_router.include_router(sync.router)
