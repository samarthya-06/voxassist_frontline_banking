import secrets
import unittest
from unittest.mock import AsyncMock, patch

import bcrypt
from fastapi import HTTPException
from pydantic import SecretStr

from backend.app.api import auth
from backend.app.services.repositories import SessionRepository, settings


class LoginTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_requires_a_stored_bcrypt_hash(self):
        password = secrets.token_urlsafe(24)
        request = auth.LoginRequest(username="104851", password=password)
        user = {
            "username": "staff1",
            "password": bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode(),
            "name": "Demo Staff",
            "branch": "Test Branch",
            "role": "staff",
        }
        with patch.object(auth.repository, "get_user", new_callable=AsyncMock) as get_user:
            get_user.return_value = user
            response = await auth.login(request)
            self.assertEqual(auth.decode_token_value(response.token).username, "staff1")
            get_user.assert_awaited_once_with("104851")

            for invalid_user in (None, {**user, "password": password}):
                get_user.return_value = invalid_user
                with self.assertRaises(HTTPException) as error:
                    await auth.login(request)
                self.assertEqual(error.exception.status_code, 401)

    async def test_demo_seeding_only_stores_password_hashes(self):
        staff = secrets.token_urlsafe(24)
        manager = secrets.token_urlsafe(24)
        with (
            patch.object(SessionRepository, "db") as db,
            patch.object(settings, "demo_staff_password", None),
            patch.object(settings, "demo_manager_password", None),
        ):
            db.users.update_one = AsyncMock()
            repository = SessionRepository()
            await repository._seed_demo_users()
            db.users.update_one.assert_not_called()

            settings.demo_staff_password = SecretStr(staff)
            settings.demo_manager_password = SecretStr(manager)
            await repository._seed_demo_users()
            self.assertEqual(db.users.update_one.await_count, 6)
            for call in db.users.update_one.await_args_list:
                user = call.args[1]["$setOnInsert"]
                password = manager if user["role"] == "manager" else staff
                self.assertNotEqual(user["password"], password)
                self.assertTrue(bcrypt.checkpw(password.encode(), user["password"].encode()))
