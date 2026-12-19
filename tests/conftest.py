from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractBaseUser


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture
def staff_user(db: None) -> AbstractBaseUser:
    user_model = get_user_model()
    return user_model.objects.create_user(
        username="staff_instructor",
        email="staff@example.test",
        password="test-password-123",
        is_staff=True,
    )


@pytest.fixture
def learner_user(db: None) -> AbstractBaseUser:
    user_model = get_user_model()
    return user_model.objects.create_user(
        username="learner_one",
        email="learner1@example.test",
        password="test-password-123",
        is_staff=False,
    )


@pytest.fixture
def other_learner_user(db: None) -> AbstractBaseUser:
    user_model = get_user_model()
    return user_model.objects.create_user(
        username="learner_two",
        email="learner2@example.test",
        password="test-password-123",
        is_staff=False,
    )
