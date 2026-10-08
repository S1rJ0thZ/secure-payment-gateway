"""Persistent card-network routing journal backed by SQLAlchemy."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    MetaData,
    String,
    Table,
    create_engine,
    event,
    func,
    insert,
    inspect,
    or_,
    select,
    update,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool


metadata = MetaData()

routing_requests = Table(
    "routing_requests",
    metadata,
    Column("transaction_ref", String(64), primary_key=True),
    Column("idempotency_key", String(64), nullable=False, unique=True),
    Column("request_hash", String(64), nullable=False),
    Column("issuer_bank_code", String(16), nullable=False),
    Column("acquirer_bank_code", String(16), nullable=False),
    Column("acquirer_account_number", String(34), nullable=False),
    Column("amount", String(16), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("created_at", DateTime(), nullable=False, server_default=func.current_timestamp()),
)

payments = Table(
    "payments",
    metadata,
    Column(
        "transaction_ref",
        String(64),
        ForeignKey("routing_requests.transaction_ref", ondelete="RESTRICT"),
        primary_key=True,
    ),
    Column("authorisation_id", BigInteger()),
    Column("authorisation_decision", String(16)),
    Column("decline_reason", String(100)),
    Column("settlement_ref", String(64), unique=True),
    Column(
        "phase",
        String(32),
        nullable=False,
        server_default="authorisation_pending",
    ),
    Column("debit_id", BigInteger()),
    Column("credit_id", BigInteger()),
    Column("reversal_id", BigInteger()),
    Column("settlement_failure_code", String(100)),
    Column("updated_at", DateTime(), nullable=False, server_default=func.current_timestamp()),
    CheckConstraint(
        "authorisation_decision IS NULL OR "
        "authorisation_decision IN ('approved', 'declined')",
        name="ck_payments_authorisation_decision",
    ),
)


class JournalUnavailable(RuntimeError):
    """Raised when the routing journal cannot be read or updated."""


class JournalConflict(RuntimeError):
    """Raised when an idempotency key is reused for a different payment."""


class RoutingJournal:
    """Store routing and settlement state without retaining card numbers."""

    _route_columns = (
        "transaction_ref",
        "idempotency_key",
        "request_hash",
        "issuer_bank_code",
        "acquirer_bank_code",
        "acquirer_account_number",
        "amount",
        "currency",
    )

    def __init__(self, database_url, *, ssl_ca: str | None = None):
        engine_options: dict = {"pool_pre_ping": True}
        backend_name = make_url(database_url).get_backend_name()
        if backend_name == "mysql":
            tls: dict[str, object] = {"check_hostname": False}
            if ssl_ca:
                ca_path = Path(ssl_ca)
                if not ca_path.is_file():
                    raise RuntimeError(
                        f"The card-network database CA certificate was not found: {ca_path}"
                    )
                tls = {"ca": str(ca_path), "check_hostname": True}
            engine_options["pool_recycle"] = 280
            engine_options["connect_args"] = {
                "ssl": tls,
                "connect_timeout": 10,
                "read_timeout": 15,
                "write_timeout": 15,
            }
        elif backend_name == "sqlite":
            engine_options["poolclass"] = NullPool

        self.engine = create_engine(database_url, **engine_options)
        if self.engine.dialect.name == "sqlite":
            @event.listens_for(self.engine, "connect")
            def _enable_sqlite_foreign_keys(dbapi_connection, _):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys = ON")
                cursor.close()
        try:
            metadata.create_all(self.engine)
            self._validate_schema()
        except (SQLAlchemyError, JournalUnavailable) as exc:
            self.engine.dispose()
            if isinstance(exc, JournalUnavailable):
                raise
            raise JournalUnavailable(
                "The card-network database could not be initialized."
            ) from exc

    def _validate_schema(self) -> None:
        schema = inspect(self.engine)
        expected = {
            "routing_requests": {column.name for column in routing_requests.columns},
            "payments": {column.name for column in payments.columns},
        }
        for table_name, required_columns in expected.items():
            available = {
                column["name"] for column in schema.get_columns(table_name)
            }
            missing = required_columns - available
            if missing:
                raise JournalUnavailable(
                    f"The {table_name} table is missing: {', '.join(sorted(missing))}"
                )

    def _insert_ignoring_duplicates(self, connection, table, values) -> None:
        statement = insert(table).values(**values)
        if self.engine.dialect.name == "mysql":
            statement = statement.prefix_with("IGNORE")
        elif self.engine.dialect.name == "sqlite":
            statement = statement.prefix_with("OR IGNORE")
        else:
            raise JournalUnavailable(
                f"Unsupported journal database: {self.engine.dialect.name}"
            )
        connection.execute(statement)

    def remember(self, values: tuple) -> None:
        route = dict(zip(self._route_columns, values, strict=True))
        try:
            with self.engine.begin() as connection:
                self._insert_ignoring_duplicates(
                    connection, routing_requests, route
                )
                saved = connection.execute(
                    select(*(routing_requests.c[name] for name in self._route_columns))
                    .where(
                        or_(
                            routing_requests.c.transaction_ref
                            == route["transaction_ref"],
                            routing_requests.c.idempotency_key
                            == route["idempotency_key"],
                        )
                    )
                ).mappings().all()
                if len(saved) != 1 or tuple(
                    saved[0][name] for name in self._route_columns
                ) != values:
                    raise JournalConflict
                self._insert_ignoring_duplicates(
                    connection,
                    payments,
                    {"transaction_ref": route["transaction_ref"]},
                )
        except JournalConflict:
            raise
        except SQLAlchemyError as exc:
            raise JournalUnavailable from exc

    def load_payment(self, transaction_ref: str):
        statement = (
            select(
                routing_requests.c.transaction_ref,
                routing_requests.c.issuer_bank_code,
                routing_requests.c.acquirer_bank_code,
                routing_requests.c.acquirer_account_number,
                routing_requests.c.amount,
                routing_requests.c.currency,
                payments.c.authorisation_id,
                payments.c.authorisation_decision,
                payments.c.decline_reason,
                payments.c.settlement_ref,
                payments.c.phase,
                payments.c.debit_id,
                payments.c.credit_id,
                payments.c.reversal_id,
                payments.c.settlement_failure_code,
            )
            .select_from(
                routing_requests.join(
                    payments,
                    payments.c.transaction_ref
                    == routing_requests.c.transaction_ref,
                )
            )
            .where(routing_requests.c.transaction_ref == transaction_ref)
        )
        try:
            with self.engine.connect() as connection:
                return connection.execute(statement).mappings().first()
        except SQLAlchemyError as exc:
            raise JournalUnavailable from exc

    def advance(
        self,
        transaction_ref: str,
        phases: tuple[str, ...],
        changes: dict,
    ) -> bool:
        try:
            with self.engine.begin() as connection:
                result = connection.execute(
                    update(payments)
                    .where(
                        payments.c.transaction_ref == transaction_ref,
                        payments.c.phase.in_(phases),
                    )
                    .values(**changes)
                )
                return result.rowcount == 1
        except SQLAlchemyError as exc:
            raise JournalUnavailable from exc

    def dispose(self) -> None:
        self.engine.dispose()
