"""Own foods: create, edit and delete the user's own (B-31; FR-P13, D29, algorithms.md 13.4).

`api-rules.md` "Own foods": only the owner may change or delete one; a database food,
another user's own food and a deactivated own food answer 404, like a missing row. Reads
go through `LibraryService` (database and own foods mixed, `is_custom` marks own ones).
Values are per 100 g; the request models check the ranges, protein + fat + carbs and,
on create, vegan without vegetarian. A PATCH is checked again on the food after the
change, here (the macro sum) and in the repository (the flags).
"""

from collections.abc import Collection, Mapping
from decimal import Decimal
from typing import Protocol

from app.core.errors import AppError, ErrorCode
from app.db.repositories.custom_foods import CustomFoodIn, FoodDeleted, FoodWriteError
from app.db.repositories.library import FoodRow
from app.domain.constants import OWN_FOOD_MACRO_G_MAX

MACROS = ("protein_per_100g", "fat_per_100g", "carbs_per_100g")


class CustomFoodWriter(Protocol):
    async def create(self, user_id: int, food: CustomFoodIn) -> FoodRow | FoodWriteError: ...

    async def update(
        self,
        user_id: int,
        food_id: int,
        changes: Mapping[str, object],
        allergen_ids: Collection[int] | None = None,
    ) -> FoodRow | FoodWriteError: ...

    async def delete(self, user_id: int, food_id: int) -> FoodDeleted | FoodWriteError: ...


class FoodReader(Protocol):
    async def get_food(self, user_id: int, food_id: int) -> FoodRow | None: ...


def _detail(field: str, code: str, message: str) -> dict:
    return {"field": field, "code": code, "message": message}


def macros_over_100() -> AppError:
    return AppError(
        422,
        ErrorCode.VALIDATION_ERROR,
        "Protein, fat and carbs are above 100 g per 100 g together",
        [_detail("body", "macros_over_100", "Protein + fat + carbs must be at most 100")],
    )


def _not_found() -> AppError:
    return AppError(404, ErrorCode.NOT_FOUND, "Not found")


def _error(error: FoodWriteError) -> AppError:
    if error == FoodWriteError.DUPLICATE_NAME:
        return AppError(
            409,
            ErrorCode.CONFLICT,
            "You already have a food with this name",
            [_detail("body.name", "duplicate", "Name already used by your food")],
        )
    if error == FoodWriteError.LIMIT_REACHED:
        return AppError(
            409,
            ErrorCode.CONFLICT,
            "Own food limit reached",
            [{"code": "limit_reached", "message": "Delete a food to add a new one"}],
        )
    if error == FoodWriteError.VEGAN_NOT_VEGETARIAN:
        return AppError(
            422,
            ErrorCode.VALIDATION_ERROR,
            "A vegan food is also vegetarian",
            [_detail("body.is_vegan", "vegan_not_vegetarian", "Vegan needs vegetarian")],
        )
    if error == FoodWriteError.INVALID_ALLERGENS:
        return AppError(
            422,
            ErrorCode.VALIDATION_ERROR,
            "Unknown allergen",
            [_detail("body.allergen_ids", "not_found", "Unknown allergen")],
        )
    # NOT_FOUND: missing, a database food, another user's or a deactivated own food
    return _not_found()


class CustomFoodService:
    def __init__(self, writer: CustomFoodWriter, reader: FoodReader) -> None:
        self._writer = writer
        self._reader = reader

    async def create(self, user_id: int, food: CustomFoodIn) -> FoodRow:
        result = await self._writer.create(user_id, food)
        if result == FoodWriteError.NOT_FOUND:  # the account itself is gone
            raise AppError(401, ErrorCode.UNAUTHORIZED, "Unknown user")
        if isinstance(result, FoodWriteError):
            raise _error(result)
        return result

    async def update(
        self,
        user_id: int,
        food_id: int,
        changes: Mapping[str, object],
        allergen_ids: Collection[int] | None = None,
    ) -> FoodRow:
        """PATCH: the sent fields; `allergen_ids` (when sent) replaces the whole set.
        Protein + fat + carbs is checked on the food after the change."""
        if any(field in changes for field in MACROS):
            current = await self._reader.get_food(user_id, food_id)
            if current is None or not current.is_custom:
                raise _not_found()
            total = sum(
                (Decimal(str(changes.get(f, getattr(current, f)))) for f in MACROS), Decimal(0)
            )
            if total > OWN_FOOD_MACRO_G_MAX:
                raise macros_over_100()
        result = await self._writer.update(user_id, food_id, changes, allergen_ids)
        if isinstance(result, FoodWriteError):
            raise _error(result)
        return result

    async def delete(self, user_id: int, food_id: int) -> None:
        """D29: deleted, or deactivated when a log or a plan meal uses it; 204 either way."""
        result = await self._writer.delete(user_id, food_id)
        if isinstance(result, FoodWriteError):
            raise _error(result)
