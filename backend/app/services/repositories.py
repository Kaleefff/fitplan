"""The storage the services use; PostgreSQL in the app, in-memory fakes in tests."""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.repositories.analytics import SqlAnalyticsUnitOfWork
from app.db.repositories.body_metrics import SqlBodyMetricsUnitOfWork
from app.db.repositories.custom_exercises import SqlCustomExerciseRepository
from app.db.repositories.custom_foods import SqlCustomFoodRepository
from app.db.repositories.diet_plans import SqlDietPlanUnitOfWork
from app.db.repositories.library import SqlLibraryRepository
from app.db.repositories.nutrition_logs import SqlNutritionLogUnitOfWork
from app.db.repositories.password_resets import SqlPasswordResetRepository
from app.db.repositories.profile_data import SqlProfileUnitOfWork
from app.db.repositories.profiles import SqlProfileReader
from app.db.repositories.recognition_store import SqlRecognitionStore
from app.db.repositories.refresh_tokens import SqlRefreshTokenRepository
from app.db.repositories.reports import SqlReportStore
from app.db.repositories.schedule import SqlScheduleUnitOfWork
from app.db.repositories.sync import SqlSyncItemUnitOfWork
from app.db.repositories.training_plans import SqlTrainingPlanUnitOfWork
from app.db.repositories.users import SqlUserRepository
from app.db.repositories.workouts import SqlWorkoutUnitOfWork
from app.db.session import get_sessionmaker
from app.services.analytics import AnalyticsUnitOfWork
from app.services.auth import UserRepository
from app.services.body_metrics import BodyMetricsUnitOfWork
from app.services.custom_exercises import CustomExerciseWriter
from app.services.custom_foods import CustomFoodWriter
from app.services.diet_plans import DietPlanUnitOfWork
from app.services.library import LibraryReader
from app.services.nutrition import ProfileReader
from app.services.nutrition_logs import NutritionLogUnitOfWork
from app.services.password_reset import PasswordResetRepository
from app.services.profile import ProfileUnitOfWork
from app.services.recognition import RecognitionStore
from app.services.reports import ReportStore
from app.services.schedule import ScheduleUnitOfWork
from app.services.sync import SyncUnitOfWork
from app.services.tokens import RefreshTokenRepository
from app.services.training_plans import TrainingPlanUnitOfWork
from app.services.workouts import WorkoutUnitOfWork


@dataclass(frozen=True)
class Repositories:
    users: UserRepository
    reports: ReportStore
    refresh_tokens: RefreshTokenRepository
    profiles: ProfileReader
    recognition: RecognitionStore
    workouts: WorkoutUnitOfWork
    training_plans: TrainingPlanUnitOfWork
    profile_data: ProfileUnitOfWork
    password_resets: PasswordResetRepository
    body_metrics: BodyMetricsUnitOfWork
    schedule: ScheduleUnitOfWork
    diet_plans: DietPlanUnitOfWork
    analytics: AnalyticsUnitOfWork
    library: LibraryReader
    nutrition_logs: NutritionLogUnitOfWork
    custom_exercises: CustomExerciseWriter
    custom_foods: CustomFoodWriter
    sync: SyncUnitOfWork


def sql_repositories(sessions: async_sessionmaker[AsyncSession] | None = None) -> Repositories:
    """No connection is opened here; the shared engine connects on first use. Tests pass
    the sessions of their own database."""
    sessions = sessions or get_sessionmaker()
    return Repositories(
        users=SqlUserRepository(sessions),
        reports=SqlReportStore(sessions),
        refresh_tokens=SqlRefreshTokenRepository(sessions),
        profiles=SqlProfileReader(sessions),
        recognition=SqlRecognitionStore(sessions),
        workouts=SqlWorkoutUnitOfWork(sessions),
        training_plans=SqlTrainingPlanUnitOfWork(sessions),
        profile_data=SqlProfileUnitOfWork(sessions),
        password_resets=SqlPasswordResetRepository(sessions),
        body_metrics=SqlBodyMetricsUnitOfWork(sessions),
        schedule=SqlScheduleUnitOfWork(sessions),
        diet_plans=SqlDietPlanUnitOfWork(sessions),
        analytics=SqlAnalyticsUnitOfWork(sessions),
        library=SqlLibraryRepository(sessions),
        nutrition_logs=SqlNutritionLogUnitOfWork(sessions),
        custom_exercises=SqlCustomExerciseRepository(sessions),
        custom_foods=SqlCustomFoodRepository(sessions),
        sync=SqlSyncItemUnitOfWork(sessions),
    )
