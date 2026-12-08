"""The pre-upgrade check, run the way `scripts/upgrade.sh` runs it.

`f5a6b7c8d9e0` refuses an upgrade when two accounts hold one address in
different cases. The refusal is correct; running it only after the stack had
been replaced was not, because that turns a data problem into downtime (#194).

These tests hold a throwaway database at `e2f3a4b5c6d7` — the revision *before*
that migration — because once it has run, `uq_users_email_lower` makes the
duplicate impossible to create. That is the whole point of the index, and it is
also why a check for an applied revision passes by construction.

The CLI is driven as a real subprocess, like `test_cli_install_path.py`: the
exit code is what `upgrade.sh` branches on, so asserting it in-process would
test something the operator never runs.
"""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from app.core.config import settings

BASE_URL = os.getenv("DATABASE_TEST_URL", settings.DATABASE_TEST_URL)
_WORKER = os.getenv("PYTEST_XDIST_WORKER", "master")
SCRATCH = f"memship_preflight_test_{_WORKER}"

# The revision immediately before the one that can refuse.
BEFORE_THE_GUARD = "e2f3a4b5c6d7"


def _server_url() -> str:
    return BASE_URL.rsplit("/", 1)[0] + "/postgres"


def _scratch_url() -> str:
    return BASE_URL.rsplit("/", 1)[0] + f"/{SCRATCH}"


def _migrate_to(revision: str) -> None:
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", _scratch_url())
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = _scratch_url()
    try:
        command.upgrade(cfg, revision)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


@pytest.fixture
def pre_guard_db():
    """A database one revision short of the guard, so duplicates are possible."""
    admin = sa.create_engine(_server_url(), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
            conn.execute(sa.text(f'CREATE DATABASE "{SCRATCH}"'))
    except sa.exc.OperationalError as exc:
        pytest.skip(f"no database server for the preflight test: {exc}")

    _migrate_to(BEFORE_THE_GUARD)
    engine = sa.create_engine(_scratch_url())
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
        admin.dispose()


def _preflight(url=None):
    env = {**os.environ, "DATABASE_URL": url or _scratch_url()}
    return subprocess.run(
        [sys.executable, "-m", "app.cli.preflight"],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def _add_user(engine, email, name="Case"):
    with engine.begin() as conn:
        person_id = conn.execute(
            sa.text(
                "INSERT INTO persons (first_name, last_name, email) "
                "VALUES (:n, 'Clash', :e) RETURNING id"
            ),
            {"n": name, "e": email},
        ).scalar_one()
        conn.execute(
            sa.text(
                "INSERT INTO users (person_id, email, password_hash, is_active) "
                "VALUES (:p, :e, 'x', true)"
            ),
            {"p": person_id, "e": email},
        )


class TestItAnswersBeforeAnythingIsReplaced:
    def test_clean_data_passes(self, pre_guard_db):
        _add_user(pre_guard_db, "only.one@example.org")

        result = _preflight()

        assert result.returncode == 0, result.stdout + result.stderr
        assert "nothing blocking" in result.stdout

    def test_a_case_duplicate_is_refused(self, pre_guard_db):
        _add_user(pre_guard_db, "clash@example.org", name="First")
        _add_user(pre_guard_db, "Clash@Example.ORG", name="Second")

        result = _preflight()

        assert result.returncode == 1, result.stdout + result.stderr
        assert "would be refused" in result.stdout
        assert "clash@example.org" in result.stdout

    def test_it_names_the_revision_that_would_refuse(self, pre_guard_db):
        """An operator has to know which migration to read about."""
        _add_user(pre_guard_db, "clash@example.org", name="First")
        _add_user(pre_guard_db, "Clash@Example.ORG", name="Second")

        assert "f5a6b7c8d9e0" in _preflight().stdout

    def test_it_says_the_instance_is_untouched(self, pre_guard_db):
        """The report is read by someone whose upgrade just stopped. Saying the
        instance is still running is the difference between a refusal and an
        outage."""
        _add_user(pre_guard_db, "clash@example.org", name="First")
        _add_user(pre_guard_db, "Clash@Example.ORG", name="Second")

        assert "still running" in _preflight().stdout

    def test_it_writes_nothing(self, pre_guard_db):
        """A check that mutates is not a check. The migration's own guard makes
        no writes before raising, and neither may this."""
        _add_user(pre_guard_db, "clash@example.org", name="First")
        _add_user(pre_guard_db, "Clash@Example.ORG", name="Second")
        with pre_guard_db.connect() as conn:
            before = conn.execute(
                sa.text("SELECT id, email FROM users ORDER BY id")
            ).all()
            revision_before = conn.execute(
                sa.text("SELECT version_num FROM alembic_version")
            ).scalar_one()

        _preflight()

        with pre_guard_db.connect() as conn:
            assert conn.execute(sa.text("SELECT id, email FROM users ORDER BY id")).all() == before
            assert (
                conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
                == revision_before
            )


class TestWhenItCannotLook:
    def test_an_unreachable_database_is_not_reported_as_clear(self):
        """Being unable to look is not the same as having looked, and the caller
        is about to replace a running instance. Distinct exit code so
        `upgrade.sh` can say which happened."""
        dead = BASE_URL.rsplit("/", 1)[0].replace("@", "@bad-host-") + "/nothing"

        result = _preflight(url=dead)

        assert result.returncode == 2
        assert "could not run" in result.stderr


@pytest.fixture
def head_db():
    """A database at the current head, where `members.user_id` no longer
    exists: `29a3872dad10` drops it and the member link now goes through the
    party."""
    admin = sa.create_engine(_server_url(), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
            conn.execute(sa.text(f'CREATE DATABASE "{SCRATCH}"'))
    except sa.exc.OperationalError as exc:
        pytest.skip(f"no database server for the preflight test: {exc}")

    _migrate_to("head")
    engine = sa.create_engine(_scratch_url())
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
        admin.dispose()


class TestItSurvivesTheSchemaMovingUnderIt:
    """A `preflight_check` is stored as a historical record but executed as
    live code, so it keeps running against databases built long after its own
    migration. `f5a6b7c8d9e0`'s check reads `members.user_id`, which
    `29a3872dad10:196` drops, so on any 3.0.0 database the module raised and
    returned 2, and `scripts/upgrade.sh` turned that into a refusal.

    The upgrade *to* 3.0.0 was never affected: the column still exists at
    2.19.0 while the gate runs. Every upgrade *from* it was (memship#476).
    """

    def test_a_3_0_0_database_can_still_be_checked(self, head_db):
        result = _preflight()

        assert result.returncode == 0, result.stdout + result.stderr

    def test_it_says_nothing_is_pending_rather_than_claiming_a_pass(self, head_db):
        """A database already at the target has nothing to examine. Saying so
        is different from reporting checks that ran."""
        assert "nothing pending" in _preflight().stdout


# v2.19.0's head: the state a real instance upgrades to 3.0.0 from.
V2_19_HEAD = "d6f0e949ffef"

VERSIONS_DIR = Path(__file__).resolve().parents[2] / "alembic" / "versions"


def _revision_graph() -> dict[str, tuple[str, ...]]:
    """``revision -> parents``, read from the migration files' own
    ``revision`` / ``down_revision`` assignments rather than asked of the
    preflight module or of alembic, so the expected count shares nothing with
    the walker under test."""
    graph: dict[str, tuple[str, ...]] = {}
    for path in VERSIONS_DIR.glob("*.py"):
        fields: dict[str, object] = {}
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names = [node.target.id]
            elif isinstance(node, ast.Assign):
                names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            else:
                continue
            for name in names:
                if name in ("revision", "down_revision") and node.value is not None:
                    fields[name] = ast.literal_eval(node.value)
        down = fields.get("down_revision")
        if isinstance(down, (tuple, list)):
            parents = tuple(down)
        else:
            parents = (down,) if down else ()
        graph[fields["revision"]] = parents
    return graph


def _ancestors(graph: dict[str, tuple[str, ...]], revision: str) -> set[str]:
    seen: set[str] = set()
    stack = [revision]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(graph[current])
    return seen


def _migrations_after(lower: str) -> int:
    """How many revisions an upgrade from ``lower`` to head applies.

    A set difference between the two ancestries rather than a linear walk,
    because the tree holds a merge revision carrying two parents and following
    only one of them would drop a whole leg of the graph.
    """
    graph = _revision_graph()
    claimed = {parent for parents in graph.values() for parent in parents}
    heads = [revision for revision in graph if revision not in claimed]
    assert len(heads) == 1, f"one head expected, the files define {heads}"
    pending = _ancestors(graph, heads[0]) - _ancestors(graph, lower)
    # A derived count equal to the whole history would quietly pass on the
    # original bug, where the gate reported the repository instead of the
    # upgrade.
    assert 0 < len(pending) < len(graph)
    return len(pending)


@pytest.fixture
def db_at_2_19():
    """v2.19.0's head: the state a real instance upgrades to 3.0.0 from."""
    admin = sa.create_engine(_server_url(), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
            conn.execute(sa.text(f'CREATE DATABASE "{SCRATCH}"'))
    except sa.exc.OperationalError as exc:
        pytest.skip(f"no database server for the preflight test: {exc}")

    _migrate_to(V2_19_HEAD)
    engine = sa.create_engine(_scratch_url())
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
        admin.dispose()


# The account-switch collapse: the newest revision declaring a check
# (memship-context#80), so the range pending after it is the one where the
# gate still examines nothing.
AT_THE_COLLAPSE = "d4b7c1e95a62"


@pytest.fixture
def db_at_collapse():
    """A database where `d4b7c1e95a62` is already applied."""
    admin = sa.create_engine(_server_url(), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
            conn.execute(sa.text(f'CREATE DATABASE "{SCRATCH}"'))
    except sa.exc.OperationalError as exc:
        pytest.skip(f"no database server for the preflight test: {exc}")

    _migrate_to(AT_THE_COLLAPSE)
    engine = sa.create_engine(_scratch_url())
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
        admin.dispose()


class TestItReportsWhatThisUpgradeActuallyExamined:
    """The 3.0.0 upgrade's gate reported "2 run, nothing blocking" while both
    revisions it named were already applied and none of the eight being applied
    declared anything. The count described the repository's history rather than
    the upgrade. This is the reporting half of memship-context#80.
    """

    def test_it_counts_the_pending_migrations_not_the_whole_history(self, db_at_2_19):
        """The expected number is derived by walking the revision files on
        disk (`_migrations_after`), never by asking the preflight code: an
        expectation taken from the code under test would pass whatever the
        gate reported, and the gate once reported the whole history as this
        upgrade's work. A literal used to pin the same property, at the cost
        of a hand edit on every new migration (#655)."""
        expected = _migrations_after(V2_19_HEAD)

        out = _preflight().stdout

        assert f"{expected} migrations pending" in out

    def test_it_says_how_many_pending_migrations_declared_a_check(self, db_at_2_19):
        """Since memship-context#80 gave `d4b7c1e95a62` a check, the 2.19.0
        range is no longer silent: the gate must say one pending migration
        declared something, not read as if nothing was examined."""
        out = _preflight().stdout

        assert "1 declared a check, nothing blocking" in out

    def test_it_says_plainly_that_none_declares_a_precondition(self, db_at_collapse):
        """The silence is the finding. A gate that examined nothing must not
        read like one that examined something. Asserted at `d4b7c1e95a62`
        rather than at 2.19.0 because memship-context#80 gave that revision a
        check, so the last silent range starts where it is already applied."""
        out = _preflight().stdout

        assert "none of which declares a data precondition" in out


class TestABrokenCheckDoesNotTakeTheOthersWithIt:
    """memship#476's shape, against a real server.

    The unit tests beside this pin which outcome each check produces. They
    cannot pin the reason every check needs its own connection: a statement
    that fails aborts the Postgres transaction it ran in, so a shared
    connection would leave every later check raising "current transaction is
    aborted" and report one broken check as all of them broken.
    """

    @staticmethod
    def _cannot_run(conn):
        # Invalid at every revision, so this does not quietly start working.
        return conn.execute(sa.text("SELECT 1 FROM table_that_does_not_exist")).scalar()

    @staticmethod
    def _refuses(conn):
        count = conn.execute(sa.text("SELECT count(*) FROM users")).scalar_one()
        return f"would refuse, having seen {count} account(s)"

    def test_a_check_after_a_failed_statement_can_still_query(self, pre_guard_db):
        from app.cli.preflight import evaluate

        _add_user(pre_guard_db, "someone@example.org")

        blocks, unrunnable = evaluate(
            pre_guard_db,
            [("broken", self._cannot_run), ("later", self._refuses)],
        )

        assert [revision for revision, _ in unrunnable] == ["broken"]
        assert [revision for revision, _ in blocks] == ["later"]
        assert "having seen 1 account(s)" in blocks[0][1]

    def test_the_gate_still_refuses_and_names_the_broken_check(
        self, pre_guard_db, monkeypatch, capsys
    ):
        """Exit 2 does not soften. Being unable to look is not having looked;
        what changed is that the operator is told which check broke and that
        the others were consulted."""
        from app.cli import preflight

        monkeypatch.setattr(preflight.settings, "DATABASE_URL", _scratch_url())
        monkeypatch.setattr(
            preflight,
            "pending_checks",
            lambda current, target: [
                ("broken", self._cannot_run),
                ("later", lambda conn: None),
            ],
        )

        status = preflight.main()

        assert status == 2
        err = capsys.readouterr().err
        assert "broken could not run" in err
        assert "1 check(s) ran and found nothing blocking" in err


# The revision immediately before the account-switch collapse, where both
# switches still exist and can contradict each other.
BEFORE_THE_COLLAPSE = "9eb3195512c9"


@pytest.fixture
def pre_collapse_db():
    """A database one revision short of `d4b7c1e95a62`. Once the collapse has
    run, `is_active` is gone and the contradiction cannot be written."""
    admin = sa.create_engine(_server_url(), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
            conn.execute(sa.text(f'CREATE DATABASE "{SCRATCH}"'))
    except sa.exc.OperationalError as exc:
        pytest.skip(f"no database server for the preflight test: {exc}")

    _migrate_to(BEFORE_THE_COLLAPSE)
    engine = sa.create_engine(_scratch_url())
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
        admin.dispose()


def _add_switch_user(engine, email, *, is_active, is_locked=None, locked_reason=None):
    """A login at the pre-collapse schema, where users hang off a party."""
    with engine.begin() as conn:
        party_id = conn.execute(
            sa.text(
                "INSERT INTO party (kind, display_name, email) "
                "VALUES ('person', :e, :e) RETURNING id"
            ),
            {"e": email},
        ).scalar_one()
        conn.execute(
            sa.text(
                "INSERT INTO users (party_id, email, password_hash, is_active, "
                "                   is_locked, locked_reason) "
                "VALUES (:p, :e, 'x', :a, :l, :r)"
            ),
            {
                "p": party_id,
                "e": email,
                "a": is_active,
                "l": is_locked,
                "r": locked_reason,
            },
        )


class TestTheAccountSwitchCollapseDeclaresItsPrecondition:
    """`d4b7c1e95a62` states its correctness condition in prose — after the
    backfill, `NOT is_locked` must select exactly the rows the old
    `WHERE is_active` index selected — and until memship-context#80 declared
    no check. The one data shape that breaks the condition is an account
    switched on and locked at once, which the downgrade path can produce: it
    deliberately leaves the lock columns in place, and an administrator
    reactivating through the old is_active endpoint touches only that column.
    """

    def test_consistent_switches_pass(self, pre_collapse_db):
        _add_switch_user(pre_collapse_db, "on@example.org", is_active=True)
        _add_switch_user(
            pre_collapse_db,
            "off.and.locked@example.org",
            is_active=False,
            is_locked=True,
            locked_reason="Locked by hand, for conduct",
        )
        _add_switch_user(pre_collapse_db, "plain.off@example.org", is_active=False)

        result = _preflight()

        assert result.returncode == 0, result.stdout + result.stderr
        assert "nothing blocking" in result.stdout

    def test_an_account_switched_on_and_locked_is_refused(self, pre_collapse_db):
        _add_switch_user(
            pre_collapse_db,
            "contradiction@example.org",
            is_active=True,
            is_locked=True,
            locked_reason="Locked by hand, for conduct",
        )

        result = _preflight()

        assert result.returncode == 1, result.stdout + result.stderr
        assert "would be refused" in result.stdout
        assert "d4b7c1e95a62" in result.stdout
        assert "contradiction@example.org" in result.stdout

    def test_the_migration_itself_refuses_the_same_contradiction(self, pre_collapse_db):
        """`alembic upgrade head` on container start never runs the CLI gate,
        so the migration re-invokes the check itself — one function with two
        callers, like both checks before it — and makes no writes first."""
        _add_switch_user(
            pre_collapse_db,
            "contradiction@example.org",
            is_active=True,
            is_locked=True,
        )

        with pytest.raises(RuntimeError, match="switched on"):
            _migrate_to("d4b7c1e95a62")

        with pre_collapse_db.connect() as conn:
            assert (
                conn.execute(
                    sa.text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                == BEFORE_THE_COLLAPSE
            )
