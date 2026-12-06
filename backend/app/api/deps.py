from dataclasses import dataclass
from typing import Annotated, Protocol

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AfterValidator
from pydantic_core import PydanticCustomError

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.core.rate_limit import RateLimiter
from app.core.security import InvalidTokenError, decode_access_token
from app.services.account import AccountService
from app.services.analytics import AnalyticsService
from app.services.auth import AuthService, UserRepository
from app.services.body_metrics import BodyMetricsService
from app.services.custom_exercises import CustomExerciseService
from app.services.custom_foods import CustomFoodService
from app.services.diet_plans import DietPlanService
from app.services.health import HealthChecker
from app.services.library import LibraryService
from app.services.meal_suggestions import MealSuggestionService
from app.services.nutrition import ProfileReader
from app.services.nutrition_logs import NutritionLogService
from app.services.password_reset import PasswordResetService
from app.services.profile import ProfileService
from app.services.recognition import RecognitionService
from app.services.reports import ReportService
from app.services.schedule import ScheduleService
from app.services.sync import SyncService
from app.services.training_plans import TrainingPlanService
from app.services.workouts import WorkoutService

# Same scheme name as the contract (`components.securitySchemes.bearerAuth`)
_bearer = HTTPBearer(scheme_name="bearerAuth", auto_error=False)


def _no_nul(text: str) -> str:
    # PostgreSQL text cannot hold NUL: 422 at the field (api-rules.md "Conventions")
    if "\x00" in text:
        raise PydanticCustomError("invalid_value", "Text must not contain the NUL character")
    return text


# Metadata of every free-text request field that is stored or searched
NoNul = AfterValidator(_no_nul)


def get_health_checker(request: Request) -> HealthChecker:
    return request.app.state.health_checker


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_profile_reader(request: Request) -> ProfileReader:
    return request.app.state.profile_reader


def get_auth_service(request: Request) -> AuthService:
    return request.app.state.auth_service


def get_user_repository(request: Request) -> UserRepository:
    return request.app.state.users


def get_workout_service(request: Request) -> WorkoutService:
    return request.app.state.workout_service


def get_training_plan_service(request: Request) -> TrainingPlanService:
    return request.app.state.training_plan_service


def get_profile_service(request: Request) -> ProfileService:
    return request.app.state.profile_service


def get_password_reset_service(request: Request) -> PasswordResetService:
    return request.app.state.password_reset_service


def get_account_service(request: Request) -> AccountService:
    return request.app.state.account_service


def get_body_metrics_service(request: Request) -> BodyMetricsService:
    return request.app.state.body_metrics_service


def get_schedule_service(request: Request) -> ScheduleService:
    return request.app.state.schedule_service


def get_diet_plan_service(request: Request) -> DietPlanService:
    return request.app.state.diet_plan_service


def get_analytics_service(request: Request) -> AnalyticsService:
    return request.app.state.analytics_service


def get_report_service(request: Request) -> ReportService:
    return request.app.state.report_service


def get_library_service(request: Request) -> LibraryService:
    return request.app.state.library_service


def get_custom_exercise_service(request: Request) -> CustomExerciseService:
    return request.app.state.custom_exercise_service


def get_custom_food_service(request: Request) -> CustomFoodService:
    return request.app.state.custom_food_service


def get_nutrition_log_service(request: Request) -> NutritionLogService:
    return request.app.state.nutrition_log_service


def get_sync_service(request: Request) -> SyncService:
    return request.app.state.sync_service


def get_recognition_service(request: Request) -> RecognitionService:
    return request.app.state.recognition_service


def get_meal_suggestion_service(request: Request) -> MealSuggestionService:
    return request.app.state.meal_suggestion_service


@dataclass(frozen=True)
class CurrentUser:
    id: int


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> CurrentUser:
    if credentials is None:
        raise AppError(401, ErrorCode.UNAUTHORIZED, "Missing access token")
    try:
        user_id = decode_access_token(credentials.credentials, settings.jwt_signing_key())
    except InvalidTokenError:
        raise AppError(401, ErrorCode.UNAUTHORIZED, "Invalid or expired access token") from None
    return CurrentUser(id=user_id)


def auth_rate_limit(request: Request) -> None:
    """Dependency for register, login, forgot and reset password and password-checking account
    routes."""
    limiter: RateLimiter = request.app.state.auth_rate_limiter
    client_ip = request.client.host if request.client else "unknown"
    retry_after = limiter.hit((client_ip, request.scope["route"].path))
    if retry_after is not None:
        raise AppError(
            429,
            ErrorCode.RATE_LIMITED,
            "Too many requests",
            headers={"Retry-After": str(retry_after)},
        )


class Owned(Protocol):
    user_id: int


def owned_or_404[OwnedT: Owned](row: OwnedT | None, user: CurrentUser) -> OwnedT:
    """Object-level authorization: another user's row looks exactly like a missing one."""
    if row is None or row.user_id != user.id:
        raise AppError(404, ErrorCode.NOT_FOUND, "Not found")
    return row
