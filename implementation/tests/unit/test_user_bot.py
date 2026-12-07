"""Unit tests for TelegramUserBot: the test account talks to the bot over MTProto (ADR-006).

Telethon is replaced by a fake client, so nothing touches the network.
"""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from telethon.crypto import AuthKey
from telethon.sessions import StringSession

from testforge.telegram import TelegramBot
from testforge.telegram.user_bot import TelegramUserBot, TelegramUserBotError
from testforge.account_lock import AccountRunBlocked, hold_test_account
from testforge.executor import ScenarioExecutor
from testforge.scenarios import ActionType, Scenario, Step

BOT_ID = 777000111
ME_ID = 555000222
NOW = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)


def _session_string() -> str:
    """A well-formed session string: Telethon decodes it when the client is created."""
    session = StringSession()
    session.set_dc(2, "149.154.167.51", 443)
    session.auth_key = AuthKey(bytes(range(256)))
    return session.save()


ENV = {
    "TESTFORGE_TG_API_ID": "123456",
    "TESTFORGE_TG_API_HASH": "0123456789abcdef0123456789abcdef",
    "TESTFORGE_TG_SESSION": _session_string(),
    "TESTFORGE_TG_BOT": "@ask_toby_staging_bot",
    "TESTFORGE_TG_ACCOUNT_ID": "acct-7",
    "TESTFORGE_TG_USER_ID": str(ME_ID),
}


class FakeTelethonClient:
    """Stands in for telethon.TelegramClient. Records calls and delivers replies on demand."""

    def __init__(
        self, *, authorized: bool = True, bot_is_bot: bool = True, me_id: int = ME_ID
    ) -> None:
        self.authorized = authorized
        self.bot_is_bot = bot_is_bot
        self.me_id = me_id
        self.sent: list[tuple[int, str]] = []
        self.files: list[dict[str, object]] = []
        self.handlers: list[tuple[object, object]] = []
        self.disconnected = False
        self._ids = iter(range(1, 1000))

    async def connect(self) -> None:
        return None

    async def is_user_authorized(self) -> bool:
        return self.authorized

    async def get_me(self) -> SimpleNamespace:
        return SimpleNamespace(id=self.me_id, first_name="Tester", username="tester")

    async def get_entity(self, username: str) -> SimpleNamespace:
        return SimpleNamespace(id=BOT_ID, bot=self.bot_is_bot, username=username)

    def add_event_handler(self, callback: object, event: object) -> None:
        self.handlers.append((callback, event))

    async def send_message(self, entity: int, text: str) -> SimpleNamespace:
        self.sent.append((entity, text))
        return SimpleNamespace(id=next(self._ids), date=NOW, chat_id=BOT_ID)

    async def send_file(
        self,
        entity: int,
        file: object,
        caption: str | None = None,
        force_document: bool = False,
    ) -> SimpleNamespace:
        self.files.append(
            {"entity": entity, "file": file, "caption": caption, "force_document": force_document}
        )
        return SimpleNamespace(id=next(self._ids), date=NOW, chat_id=BOT_ID)

    async def disconnect(self) -> None:
        self.disconnected = True

    async def deliver(self, text: str, message_id: int = 900) -> None:
        """Simulate the bot's reply the way Telethon does: call the registered handler."""
        event = SimpleNamespace(
            chat_id=BOT_ID,
            message=SimpleNamespace(id=message_id, date=NOW, message=text, sender_id=BOT_ID),
        )
        for callback, _ in self.handlers:
            await callback(event)


async def started(
    fake: FakeTelethonClient | None = None,
) -> tuple[TelegramUserBot, FakeTelethonClient]:
    fake = fake or FakeTelethonClient()
    bot = TelegramUserBot(fake, "@ask_toby_staging_bot")
    await bot.start()
    return bot, fake


class TestSettings:
    def test_missing_variables_are_named(self):
        env = {name: value for name, value in ENV.items() if name != "TESTFORGE_TG_SESSION"}

        with pytest.raises(TelegramUserBotError, match="TESTFORGE_TG_SESSION"):
            TelegramUserBot.from_env(env)

    def test_api_id_must_be_a_number(self):
        with pytest.raises(TelegramUserBotError, match="TESTFORGE_TG_API_ID must be a number"):
            TelegramUserBot.from_env({**ENV, "TESTFORGE_TG_API_ID": "abc"})

    def test_from_env_strips_the_at_sign_from_the_bot_name(self):
        bot = TelegramUserBot.from_env(ENV)

        assert bot.bot_username == "ask_toby_staging_bot"
        assert bot.test_account_id == "acct-7"
        assert bot.expected_user_id == ME_ID
        assert bot.sent_messages == []

    def test_from_env_keeps_legacy_adapter_settings_usable_without_run_binding(self):
        legacy_env = {key: value for key, value in ENV.items() if key not in {
            "TESTFORGE_TG_ACCOUNT_ID", "TESTFORGE_TG_USER_ID"
        }}

        bot = TelegramUserBot.from_env(legacy_env)

        assert bot.test_account_id is None
        assert bot.expected_user_id is None

    @pytest.mark.parametrize("value", ["", " 555000222", "555000222 ", "0", "-1", "abc"])
    def test_user_id_must_be_a_positive_unpadded_decimal(self, value):
        with pytest.raises(TelegramUserBotError, match="TESTFORGE_TG_USER_ID"):
            TelegramUserBot.from_env({**ENV, "TESTFORGE_TG_USER_ID": value})

    def test_account_id_is_preserved_exactly_for_canonical_lock_key(self):
        bot = TelegramUserBot.from_env({**ENV, "TESTFORGE_TG_ACCOUNT_ID": "Acct-A"})

        assert bot.test_account_id == "Acct-A"


class TestStart:
    @pytest.mark.asyncio
    async def test_refuses_a_session_that_is_not_authorized(self):
        bot = TelegramUserBot(FakeTelethonClient(authorized=False), "ask_toby_staging_bot")

        with pytest.raises(TelegramUserBotError, match=r"telegram_login\.py"):
            await bot.start()

    @pytest.mark.asyncio
    async def test_refuses_a_target_that_is_not_a_bot(self):
        bot = TelegramUserBot(FakeTelethonClient(bot_is_bot=False), "ask_toby_staging_bot")

        with pytest.raises(TelegramUserBotError, match="is not a bot"):
            await bot.start()

    @pytest.mark.asyncio
    async def test_listens_only_to_messages_from_the_bot(self):
        _, fake = await started()

        assert len(fake.handlers) == 1
        _, event = fake.handlers[0]
        assert event.from_users == BOT_ID

    @pytest.mark.asyncio
    async def test_second_start_does_not_add_a_second_listener(self):
        bot, fake = await started()

        await bot.start()

        assert len(fake.handlers) == 1

    @pytest.mark.asyncio
    async def test_start_exposes_actual_authenticated_telegram_user_id(self):
        bot = TelegramUserBot(
            FakeTelethonClient(),
            "ask_toby_staging_bot",
            test_account_id="acct-7",
            expected_user_id=ME_ID,
        )

        await bot.start()

        assert bot.authenticated_user_id == ME_ID


class TestSending:
    @pytest.mark.asyncio
    async def test_send_message_goes_to_the_bot_and_is_recorded(self):
        bot, fake = await started()

        message = await bot.send_message("/start")

        assert fake.sent == [(BOT_ID, "/start")]
        assert message.text == "/start"
        assert message.from_user.id == ME_ID
        assert message.from_user.is_bot is False
        assert bot.sent_messages == [message]

    @pytest.mark.asyncio
    async def test_document_is_sent_as_a_file_not_a_photo(self, tmp_path):
        bot, fake = await started()
        pdf = tmp_path / "lab_report.pdf"
        pdf.write_bytes(b"%PDF-1.4 test")

        message = await bot.send_document(pdf, caption="Мои анализы")

        assert fake.files == [
            {"entity": BOT_ID, "file": pdf, "caption": "Мои анализы", "force_document": True}
        ]
        assert message.document == {"file_name": "lab_report.pdf"}

    @pytest.mark.asyncio
    async def test_sending_before_start_is_refused(self):
        bot = TelegramUserBot(FakeTelethonClient(), "ask_toby_staging_bot")

        with pytest.raises(TelegramUserBotError, match="start"):
            await bot.send_message("/start")


class TestReplies:
    @pytest.mark.asyncio
    async def test_replies_are_returned_once(self):
        bot, fake = await started()
        await fake.deliver("Записал.", message_id=10)
        await fake.deliver("Резюме", message_id=11)

        updates = await bot.get_updates(timeout=0)

        assert [update.message.text for update in updates] == ["Записал.", "Резюме"]
        assert [update.message.message_id for update in updates] == [10, 11]
        assert await bot.get_updates(timeout=0) == []

    @pytest.mark.asyncio
    async def test_get_updates_waits_for_a_late_reply(self):
        bot, fake = await started()
        waiting = asyncio.create_task(bot.get_updates(timeout=2))
        await asyncio.sleep(0.05)

        await fake.deliver("Резюме")
        updates = await waiting

        assert [update.message.text for update in updates] == ["Резюме"]

    @pytest.mark.asyncio
    async def test_get_updates_gives_up_after_the_timeout(self):
        bot, _ = await started()

        assert await bot.get_updates(timeout=0.05) == []

    @pytest.mark.asyncio
    async def test_reset_drops_unread_replies_and_sent_messages(self):
        bot, fake = await started()
        await bot.send_message("/start")
        await fake.deliver("Привет")

        bot.reset()

        assert bot.sent_messages == []
        assert await bot.get_updates(timeout=0) == []


class TestLifecycle:
    @pytest.mark.asyncio
    async def test_close_disconnects(self):
        bot, fake = await started()

        await bot.close()

        assert fake.disconnected is True

    def test_satisfies_the_bot_protocol(self):
        bot = TelegramUserBot(FakeTelethonClient(), "ask_toby_staging_bot")

        assert isinstance(bot, TelegramBot)


def _one_message_scenario() -> Scenario:
    return Scenario(
        id="account_lock_test",
        description="Exercise the Telegram account run guard",
        steps=[Step(action=ActionType.SEND_MESSAGE, text="/start")],
    )


class TestScenarioAccountLock:
    @pytest.mark.asyncio
    async def test_same_account_held_by_another_path_blocks_before_reset_or_send(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
        bot = TelegramUserBot(
            FakeTelethonClient(),
            "ask_toby_staging_bot",
            test_account_id="acct-7",
            expected_user_id=ME_ID,
        )
        await bot.start()
        reset_called = False

        def unexpected_reset():
            nonlocal reset_called
            reset_called = True

        bot.reset = unexpected_reset
        journal_dir = tmp_path / "run-lock-blocked"
        journal_dir.mkdir()
        from testforge.reporting.agent_actions import AgentActionJournal

        journal = AgentActionJournal(journal_dir, "telegram")
        with hold_test_account("acct-7"):
            with pytest.raises(AccountRunBlocked) as exc_info:
                await ScenarioExecutor(bot).run(_one_message_scenario(), journal=journal)

        assert exc_info.value.code == "ACCOUNT_IN_USE"
        assert reset_called is False
        assert bot.client.sent == []
        rows = [
            __import__("json").loads(line)
            for line in journal.path.read_text(encoding="utf-8").splitlines()
        ]
        assert rows[-1]["status"] == "blocked"
        assert rows[-1]["error_code"] == "ACCOUNT_IN_USE"

    @pytest.mark.asyncio
    async def test_different_account_can_run_while_first_account_lock_is_held(
        self, tmp_path, monkeypatch
    ):
        import asyncio

        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
        first_entered = asyncio.Event()
        release_first = asyncio.Event()

        async def hold_first_account():
            with hold_test_account("acct-a"):
                first_entered.set()
                await release_first.wait()

        first_task = asyncio.create_task(hold_first_account())
        await asyncio.wait_for(first_entered.wait(), timeout=1)
        second_bot = TelegramUserBot(
            FakeTelethonClient(me_id=ME_ID + 1),
            "ask_toby_staging_bot",
            test_account_id="acct-b",
            expected_user_id=ME_ID + 1,
        )
        await second_bot.start()
        try:
            result = await ScenarioExecutor(second_bot).run(_one_message_scenario())
        finally:
            release_first.set()
            await first_task

        assert result.passed is True
        assert len(second_bot.client.sent) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("account_id", "expected_user_id", "actual_user_id", "expected_code"),
        [
            (None, ME_ID, ME_ID, "TEST_ACCOUNT_ID_REQUIRED"),
            ("acct-7", None, ME_ID, "TELEGRAM_ACCOUNT_UNVERIFIED"),
            ("acct-7", ME_ID, None, "TELEGRAM_ACCOUNT_UNVERIFIED"),
            ("acct-7", ME_ID, ME_ID + 1, "TELEGRAM_ACCOUNT_MISMATCH"),
        ],
    )
    async def test_missing_or_mismatched_identity_blocks_before_reset_or_send(
        self, account_id, expected_user_id, actual_user_id, expected_code
    ):
        bot = TelegramUserBot(
            FakeTelethonClient(me_id=actual_user_id or ME_ID),
            "ask_toby_staging_bot",
            test_account_id=account_id,
            expected_user_id=expected_user_id,
        )
        if actual_user_id is not None:
            await bot.start()
        reset_called = False

        def unexpected_reset():
            nonlocal reset_called
            reset_called = True

        bot.reset = unexpected_reset
        with pytest.raises(AccountRunBlocked) as exc_info:
            await ScenarioExecutor(bot).run(_one_message_scenario())

        assert exc_info.value.code == expected_code
        assert reset_called is False
        assert bot.client.sent == []

    @pytest.mark.asyncio
    async def test_unbound_environment_adapter_is_blocked_only_when_scenario_runs(self, monkeypatch):
        legacy_env = {key: value for key, value in ENV.items() if key not in {
            "TESTFORGE_TG_ACCOUNT_ID", "TESTFORGE_TG_USER_ID"
        }}
        fake = FakeTelethonClient()
        monkeypatch.setattr(
            "testforge.telegram.user_bot.TelegramClient", lambda *_args, **_kwargs: fake
        )
        bot = TelegramUserBot.from_env(legacy_env)
        await bot.start()

        with pytest.raises(AccountRunBlocked) as exc_info:
            await ScenarioExecutor(bot).run(_one_message_scenario())

        assert exc_info.value.code == "TEST_ACCOUNT_ID_REQUIRED"
        assert bot.sent_messages == []

    @pytest.mark.asyncio
    async def test_account_lock_is_released_after_success_failure_and_cancellation(
        self, tmp_path, monkeypatch
    ):
        import asyncio

        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))

        def make_bot(client=None):
            bot = TelegramUserBot(
                client or FakeTelethonClient(),
                "ask_toby_staging_bot",
                test_account_id="acct-release",
                expected_user_id=ME_ID,
            )
            return bot

        success_bot = make_bot()
        await success_bot.start()
        assert (await ScenarioExecutor(success_bot).run(_one_message_scenario())).passed is True
        with hold_test_account("acct-release"):
            pass

        class FailingSendClient(FakeTelethonClient):
            async def send_message(self, entity: int, text: str) -> SimpleNamespace:
                raise RuntimeError("synthetic send failure")

        failure_bot = make_bot(FailingSendClient())
        await failure_bot.start()
        assert (await ScenarioExecutor(failure_bot).run(_one_message_scenario())).passed is False
        with hold_test_account("acct-release"):
            pass

        send_started = asyncio.Event()

        class HangingSendClient(FakeTelethonClient):
            async def send_message(self, entity: int, text: str) -> SimpleNamespace:
                send_started.set()
                await asyncio.Event().wait()

        cancel_bot = make_bot(HangingSendClient())
        await cancel_bot.start()
        cancel_scenario = Scenario(
            id="account_lock_cancel",
            description="Cancel while a fake Telegram send is active",
            steps=[Step(action=ActionType.SEND_MESSAGE, text="/start")],
        )
        task = asyncio.create_task(ScenarioExecutor(cancel_bot).run(cancel_scenario))
        await asyncio.wait_for(send_started.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with hold_test_account("acct-release"):
            pass
