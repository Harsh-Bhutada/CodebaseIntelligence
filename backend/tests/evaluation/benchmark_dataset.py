"""Versioned synthetic repository corpus and validated Q&A benchmark (`eval-p10-v1`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

DATASET_VERSION: Final[str] = "eval-p10-v1"
EVAL_REPO_NAME: Final[str] = "sentinel-ledger-eval"

QuestionCategory = Literal[
    "exact_symbol_lookup",
    "natural_language_semantic",
    "algorithm_explanation",
    "cross_file_dependency",
    "multi_hop_flow",
    "architecture_overview",
    "unanswerable",
]

EVAL_CORPUS_FILES: Final[dict[str, str]] = {
    "sentinel/__init__.py": '''"""Sentinel Ledger synthetic evaluation repository package."""

from sentinel.audit_exporter import AuditTrailExporter
from sentinel.config import LedgerPolicy, build_default_policy
from sentinel.errors import (
    AuthorizationError,
    InsufficientFundsError,
    LedgerError,
    RateLimitExceededError,
)
from sentinel.ledger_store import InMemoryLedgerStore
from sentinel.transfer_service import TransferWorkflow

__all__ = [
    "AuditTrailExporter",
    "AuthorizationError",
    "InMemoryLedgerStore",
    "InsufficientFundsError",
    "LedgerError",
    "LedgerPolicy",
    "RateLimitExceededError",
    "TransferWorkflow",
    "build_default_policy",
]
''',
    "sentinel/config.py": '''"""Policies for transfer safeguards and audit retention."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LedgerPolicy:
    """Immutable operating limits enforced across transfers and audit exports."""

    max_transfer_cents: int = 500_000
    require_mfa_threshold_cents: int = 100_000
    rate_window_seconds: int = 60
    max_attempts_per_window: int = 5
    audit_retention_days: int = 90


def build_default_policy(override_retention_days: int | None = None) -> LedgerPolicy:
    """Build default LedgerPolicy with an optional bounded retention override."""
    retention = 90 if override_retention_days is None else max(7, override_retention_days)
    return LedgerPolicy(audit_retention_days=retention)
''',
    "sentinel/errors.py": '''"""Domain exceptions for auth, throttling, and balance checks."""

from __future__ import annotations


class LedgerError(Exception):
    """Base exception carrying a machine-readable failure code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class AuthorizationError(LedgerError):
    """Raised when a session proof is expired, malformed, or lacks MFA."""

    def __init__(self, reason: str) -> None:
        super().__init__("AUTH_REJECTED", reason)


class RateLimitExceededError(LedgerError):
    """Raised when repeated actor attempts saturate the sliding time window."""

    def __init__(self, actor_id: str, retry_after_seconds: int) -> None:
        super().__init__(
            "RATE_LIMITED",
            f"Actor {actor_id} exceeded request budget; retry in {retry_after_seconds}s.",
        )
        self.actor_id = actor_id
        self.retry_after_seconds = retry_after_seconds


class InsufficientFundsError(LedgerError):
    """Raised when an account balance cannot cover a requested withdrawal."""

    def __init__(self, account_id: str, available_cents: int, requested_cents: int) -> None:
        super().__init__(
            "INSUFFICIENT_FUNDS",
            f"Account {account_id} holds {available_cents} cents (< {requested_cents}).",
        )
        self.account_id = account_id
        self.available_cents = available_cents
        self.requested_cents = requested_cents
''',
    "sentinel/crypto_tokens.py": '''"""Session proof signing and constant-time HMAC verification."""

from __future__ import annotations

import hashlib
import hmac

from sentinel.errors import AuthorizationError


class TokenIssuer:
    """Base contract for issuing and validating signed actor credentials."""

    def issue_session_token(self, actor_id: str, issued_at: int) -> str:
        """Create a signed proof for actor_id at epoch timestamp issued_at."""
        raise NotImplementedError

    def verify_session_token(self, token: str, now_ts: int) -> str:
        """Validate token authenticity and TTL, returning the verified actor_id."""
        raise NotImplementedError


class HmacTokenIssuer(TokenIssuer):
    """HMAC-SHA256 credential verifier enforcing constant-time digest checks."""

    def __init__(self, secret_key: bytes, ttl_seconds: int = 300) -> None:
        if len(secret_key) < 16:
            raise AuthorizationError("Signing secret must contain at least 16 bytes.")
        self._secret_key = secret_key
        self._ttl_seconds = ttl_seconds

    def _compute_digest(self, payload: str) -> str:
        mac = hmac.new(self._secret_key, payload.encode("utf-8"), hashlib.sha256)
        return mac.hexdigest()

    def issue_session_token(self, actor_id: str, issued_at: int) -> str:
        """Issue `<actor_id>:<issued_at>:<hex_digest>` signed token."""
        payload = f"{actor_id}:{issued_at}"
        digest = self._compute_digest(payload)
        return f"{payload}:{digest}"

    def verify_session_token(self, token: str, now_ts: int) -> str:
        """Verify HMAC signature via hmac.compare_digest and reject stale proofs."""
        parts = token.split(":")
        if len(parts) != 3:
            raise AuthorizationError("Malformed session token envelope.")
        actor_id, raw_ts, provided_digest = parts
        try:
            issued_at = int(raw_ts)
        except ValueError as exc:
            raise AuthorizationError("Invalid token issue timestamp.") from exc

        expected_digest = self._compute_digest(f"{actor_id}:{issued_at}")
        if not hmac.compare_digest(expected_digest, provided_digest):
            raise AuthorizationError("Signature mismatch on session token.")
        if now_ts - issued_at > self._ttl_seconds or now_ts < issued_at:
            raise AuthorizationError("Session token has expired or is not yet valid.")
        return actor_id
''',
    "sentinel/rate_limiter.py": '''"""Sliding-window actor throttling for burst protection."""

from __future__ import annotations

from collections import defaultdict

from sentinel.errors import RateLimitExceededError


class SlidingWindowLimiter:
    """Tracks recent action timestamps per actor within a bounded time horizon."""

    def __init__(self, window_seconds: int = 60, max_attempts: int = 5) -> None:
        self._window_seconds = window_seconds
        self._max_attempts = max_attempts
        self._events_by_actor: dict[str, list[int]] = defaultdict(list)

    def _prune_expired(self, actor_id: str, now_ts: int) -> list[int]:
        cutoff = now_ts - self._window_seconds
        active = [ts for ts in self._events_by_actor[actor_id] if ts > cutoff]
        self._events_by_actor[actor_id] = active
        return active

    def check_allowance(self, actor_id: str, now_ts: int) -> int:
        """Prune stale attempts, raise on saturation, and return remaining quota."""
        active = self._prune_expired(actor_id, now_ts)
        if len(active) >= self._max_attempts:
            oldest = active[0]
            retry_after = max(1, (oldest + self._window_seconds) - now_ts)
            raise RateLimitExceededError(actor_id, retry_after)
        return self._max_attempts - len(active)

    def record_attempt(self, actor_id: str, now_ts: int) -> None:
        """Record a new timestamped attempt after pruning old history."""
        active = self._prune_expired(actor_id, now_ts)
        active.append(now_ts)

    def reset_window(self, actor_id: str) -> None:
        """Clear accumulated throttle history for actor_id."""
        self._events_by_actor.pop(actor_id, None)
''',
    "sentinel/ledger_store.py": '''"""Double-entry in-memory ledger store with overdraft guards."""

from __future__ import annotations

from dataclasses import dataclass

from sentinel.errors import InsufficientFundsError


@dataclass(frozen=True)
class LedgerEntry:
    """Immutable credit or debit posting bound to an account and transfer."""

    transfer_id: str
    account_id: str
    delta_cents: int
    timestamp: int
    memo: str
    actor_token: str = ""


class InMemoryLedgerStore:
    """Maintains account postings and rejects overdraft withdrawals."""

    def __init__(self) -> None:
        self._entries: list[LedgerEntry] = []

    def get_balance(self, account_id: str) -> int:
        """Compute current balance by summing immutable entries for account_id."""
        return sum(entry.delta_cents for entry in self._entries if entry.account_id == account_id)

    def apply_debit(
        self,
        *,
        transfer_id: str,
        account_id: str,
        amount_cents: int,
        timestamp: int,
        memo: str,
        actor_token: str = "",
    ) -> LedgerEntry:
        """Verify sufficient available balance before appending a negative posting."""
        available = self.get_balance(account_id)
        if available < amount_cents:
            raise InsufficientFundsError(account_id, available, amount_cents)
        entry = LedgerEntry(
            transfer_id=transfer_id,
            account_id=account_id,
            delta_cents=-amount_cents,
            timestamp=timestamp,
            memo=memo,
            actor_token=actor_token,
        )
        self._entries.append(entry)
        return entry

    def apply_credit(
        self,
        *,
        transfer_id: str,
        account_id: str,
        amount_cents: int,
        timestamp: int,
        memo: str,
        actor_token: str = "",
    ) -> LedgerEntry:
        """Append a positive credit posting to the target account."""
        entry = LedgerEntry(
            transfer_id=transfer_id,
            account_id=account_id,
            delta_cents=amount_cents,
            timestamp=timestamp,
            memo=memo,
            actor_token=actor_token,
        )
        self._entries.append(entry)
        return entry

    def list_entries(self, account_id: str | None = None) -> list[LedgerEntry]:
        """Return chronological postings filtered optionally by account_id."""
        if account_id is None:
            return list(self._entries)
        return [entry for entry in self._entries if entry.account_id == account_id]
''',
    "sentinel/transfer_service.py": '''"""Transfer workflow linking auth, throttling, and ledger."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sentinel.config import LedgerPolicy
from sentinel.crypto_tokens import HmacTokenIssuer
from sentinel.errors import AuthorizationError
from sentinel.ledger_store import InMemoryLedgerStore, LedgerEntry
from sentinel.rate_limiter import SlidingWindowLimiter


@dataclass(frozen=True)
class TransferReceipt:
    """Outcome summary returned once both debit and credit legs commit."""

    transfer_id: str
    actor_id: str
    debit_entry: LedgerEntry
    credit_entry: LedgerEntry
    mfa_verified: bool


class TransferWorkflow:
    """Orchestrates validated transfers while enforcing rate and MFA policies."""

    def __init__(
        self,
        *,
        policy: LedgerPolicy,
        token_issuer: HmacTokenIssuer,
        limiter: SlidingWindowLimiter,
        ledger: InMemoryLedgerStore,
        webhook_hooks: list[Callable[[TransferReceipt], None]] | None = None,
    ) -> None:
        self._policy = policy
        self._token_issuer = token_issuer
        self._limiter = limiter
        self._ledger = ledger
        self._webhook_hooks = list(webhook_hooks or [])

    def execute_transfer(
        self,
        *,
        transfer_id: str,
        token: str,
        source_account: str,
        target_account: str,
        amount_cents: int,
        now_ts: int,
        mfa_confirmed: bool = False,
        memo: str = "transfer",
    ) -> TransferReceipt:
        """Authenticate caller, check throttle/MFA rules, and post atomic legs."""
        if amount_cents <= 0 or amount_cents > self._policy.max_transfer_cents:
            raise AuthorizationError("Transfer amount exceeds configured LedgerPolicy ceiling.")

        actor_id = self._token_issuer.verify_session_token(token, now_ts)
        self._limiter.record_attempt(actor_id, now_ts)
        self._limiter.check_allowance(actor_id, now_ts)

        if amount_cents >= self._policy.require_mfa_threshold_cents and not mfa_confirmed:
            raise AuthorizationError("High-value transfer requires explicit MFA confirmation.")

        debit = self._ledger.apply_debit(
            transfer_id=transfer_id,
            account_id=source_account,
            amount_cents=amount_cents,
            timestamp=now_ts,
            memo=memo,
            actor_token=token,
        )
        credit = self._ledger.apply_credit(
            transfer_id=transfer_id,
            account_id=target_account,
            amount_cents=amount_cents,
            timestamp=now_ts,
            memo=memo,
            actor_token=token,
        )
        receipt = TransferReceipt(
            transfer_id=transfer_id,
            actor_id=actor_id,
            debit_entry=debit,
            credit_entry=credit,
            mfa_verified=mfa_confirmed,
        )
        self.dispatch_webhook_plugin(receipt)
        return receipt

    def dispatch_webhook_plugin(self, receipt: TransferReceipt) -> int:
        """Invoke dynamically registered post-commit webhook callbacks safely."""
        invoked = 0
        for hook in self._webhook_hooks:
            hook(receipt)
            invoked += 1
        return invoked
''',
    "sentinel/audit_exporter.py": '''"""NDJSON audit exporter with retention and redaction."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from sentinel.config import LedgerPolicy
from sentinel.ledger_store import InMemoryLedgerStore

_SENSITIVE_KEYS: frozenset[str] = frozenset({"actor_token", "secret", "api_key", "password"})


def redact_sensitive_fields(payload: dict[str, Any]) -> dict[str, Any]:
    """Recursively mask sensitive credential keys inside nested audit records."""
    sanitized: dict[str, Any] = {}
    for key, value in payload.items():
        if key.lower() in _SENSITIVE_KEYS:
            sanitized[key] = "[REDACTED]"
        elif isinstance(value, dict):
            sanitized[key] = redact_sensitive_fields(value)
        else:
            sanitized[key] = value
    return sanitized


class AuditTrailExporter:
    """Formats bounded retention slices of ledger entries as redacted NDJSON."""

    def __init__(self, ledger: InMemoryLedgerStore, policy: LedgerPolicy) -> None:
        self._ledger = ledger
        self._policy = policy

    def export_ndjson(self, now_ts: int, account_id: str | None = None) -> str:
        """Filter postings within audit_retention_days and serialize redacted NDJSON."""
        retention_seconds = self._policy.audit_retention_days * 86_400
        min_ts = now_ts - retention_seconds
        rows: list[str] = []
        for entry in self._ledger.list_entries(account_id=account_id):
            if entry.timestamp < min_ts:
                continue
            masked = redact_sensitive_fields(asdict(entry))
            rows.append(json.dumps(masked, sort_keys=True))
        return "\\n".join(rows)
''',
}


@dataclass(frozen=True)
class EvidenceSpan:
    """Canonical ground-truth evidence span independent of chunker boundaries."""

    path: str
    start_line: int
    end_line: int
    symbol_name: str | None = None


@dataclass(frozen=True)
class BenchmarkQuestion:
    """Single validated benchmark query with track-agnostic ground-truth annotations."""

    id: str
    question: str
    category: QuestionCategory
    answerable: bool
    expected_spans: tuple[EvidenceSpan, ...]
    expected_files: tuple[str, ...]
    expected_symbols: tuple[str, ...]
    required_claims: tuple[str, ...]
    expected_abstention: bool


def _span_for(path: str, marker: str, *, symbol_name: str | None = None) -> EvidenceSpan:
    """Resolve exact 1-based line range for a symbol or top-level block in EVAL_CORPUS_FILES."""
    lines = EVAL_CORPUS_FILES[path].splitlines()
    start_idx = next(
        (idx for idx, line in enumerate(lines) if marker in line),
        None,
    )
    if start_idx is None:
        raise ValueError(f"Marker {marker!r} not found in {path}")

    start_line = start_idx + 1
    header = lines[start_idx]
    base_indent = len(header) - len(header.lstrip(" "))

    end_idx = start_idx
    for idx in range(start_idx + 1, len(lines)):
        line = lines[idx]
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent <= base_indent and not line.lstrip().startswith((")", "]", "}", "@")):
            break
        end_idx = idx
    return EvidenceSpan(
        path=path,
        start_line=start_line,
        end_line=end_idx + 1,
        symbol_name=symbol_name,
    )


def _file_span(path: str, *, symbol_name: str | None = None) -> EvidenceSpan:
    total = len(EVAL_CORPUS_FILES[path].splitlines())
    return EvidenceSpan(path=path, start_line=1, end_line=total, symbol_name=symbol_name)


def build_benchmark_questions() -> tuple[BenchmarkQuestion, ...]:
    """Construct the immutable 42-question `eval-p10-v1` validation dataset."""
    s_init = _file_span("sentinel/__init__.py")
    s_policy = _span_for("sentinel/config.py", "class LedgerPolicy:", symbol_name="LedgerPolicy")
    s_default_policy = _span_for(
        "sentinel/config.py", "def build_default_policy", symbol_name="build_default_policy"
    )
    s_err_base = _span_for("sentinel/errors.py", "class LedgerError", symbol_name="LedgerError")
    s_err_auth = _span_for(
        "sentinel/errors.py", "class AuthorizationError", symbol_name="AuthorizationError"
    )
    s_err_rate = _span_for(
        "sentinel/errors.py",
        "class RateLimitExceededError",
        symbol_name="RateLimitExceededError",
    )
    s_err_funds = _span_for(
        "sentinel/errors.py",
        "class InsufficientFundsError",
        symbol_name="InsufficientFundsError",
    )
    s_tok_base = _span_for(
        "sentinel/crypto_tokens.py", "class TokenIssuer", symbol_name="TokenIssuer"
    )
    s_hmac_cls = _span_for(
        "sentinel/crypto_tokens.py", "class HmacTokenIssuer", symbol_name="HmacTokenIssuer"
    )
    s_hmac_verify = _span_for(
        "sentinel/crypto_tokens.py",
        "def verify_session_token",
        symbol_name="HmacTokenIssuer.verify_session_token",
    )
    s_hmac_issue = _span_for(
        "sentinel/crypto_tokens.py",
        "def issue_session_token",
        symbol_name="HmacTokenIssuer.issue_session_token",
    )
    s_limiter_prune = _span_for(
        "sentinel/rate_limiter.py",
        "def _prune_expired",
        symbol_name="SlidingWindowLimiter._prune_expired",
    )
    s_limiter_check = _span_for(
        "sentinel/rate_limiter.py",
        "def check_allowance",
        symbol_name="SlidingWindowLimiter.check_allowance",
    )
    s_ledger_bal = _span_for(
        "sentinel/ledger_store.py",
        "def get_balance",
        symbol_name="InMemoryLedgerStore.get_balance",
    )
    s_ledger_debit = _span_for(
        "sentinel/ledger_store.py",
        "def apply_debit",
        symbol_name="InMemoryLedgerStore.apply_debit",
    )
    s_ledger_credit = _span_for(
        "sentinel/ledger_store.py",
        "def apply_credit",
        symbol_name="InMemoryLedgerStore.apply_credit",
    )
    s_ledger_list = _span_for(
        "sentinel/ledger_store.py",
        "def list_entries",
        symbol_name="InMemoryLedgerStore.list_entries",
    )
    s_transfer_exec = _span_for(
        "sentinel/transfer_service.py",
        "def execute_transfer",
        symbol_name="TransferWorkflow.execute_transfer",
    )
    s_transfer_hook = _span_for(
        "sentinel/transfer_service.py",
        "def dispatch_webhook_plugin",
        symbol_name="TransferWorkflow.dispatch_webhook_plugin",
    )
    s_redact = _span_for(
        "sentinel/audit_exporter.py",
        "def redact_sensitive_fields",
        symbol_name="redact_sensitive_fields",
    )
    s_export = _span_for(
        "sentinel/audit_exporter.py",
        "def export_ndjson",
        symbol_name="AuditTrailExporter.export_ndjson",
    )

    return (
        # 1. exact_symbol_lookup (6)
        BenchmarkQuestion(
            id="q01_exact_check_allowance",
            question=(
                "Where is SlidingWindowLimiter.check_allowance defined and what does it return?"
            ),
            category="exact_symbol_lookup",
            answerable=True,
            expected_spans=(s_limiter_check,),
            expected_files=("sentinel/rate_limiter.py",),
            expected_symbols=("SlidingWindowLimiter.check_allowance",),
            required_claims=("prune", "remaining quota", "RateLimitExceededError"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q02_exact_verify_token",
            question="Inspect HmacTokenIssuer.verify_session_token validation logic.",
            category="exact_symbol_lookup",
            answerable=True,
            expected_spans=(s_hmac_verify,),
            expected_files=("sentinel/crypto_tokens.py",),
            expected_symbols=("HmacTokenIssuer.verify_session_token",),
            required_claims=("hmac.compare_digest", "expired", "actor_id"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q03_exact_insufficient_funds",
            question="Where is InsufficientFundsError defined and what attributes does it store?",
            category="exact_symbol_lookup",
            answerable=True,
            expected_spans=(s_err_funds,),
            expected_files=("sentinel/errors.py",),
            expected_symbols=("InsufficientFundsError",),
            required_claims=("account_id", "available_cents", "requested_cents"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q04_exact_redact_fields",
            question="Locate redact_sensitive_fields and list what keys it masks.",
            category="exact_symbol_lookup",
            answerable=True,
            expected_spans=(s_redact,),
            expected_files=("sentinel/audit_exporter.py",),
            expected_symbols=("redact_sensitive_fields",),
            required_claims=("REDACTED", "_SENSITIVE_KEYS", "recursive"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q05_exact_apply_debit",
            question="Locate InMemoryLedgerStore.apply_debit and inspect its balance check.",
            category="exact_symbol_lookup",
            answerable=True,
            expected_spans=(s_ledger_debit,),
            expected_files=("sentinel/ledger_store.py",),
            expected_symbols=("InMemoryLedgerStore.apply_debit",),
            required_claims=("get_balance", "InsufficientFundsError", "delta_cents"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q06_exact_default_policy",
            question="Inspect build_default_policy and LedgerPolicy default field values.",
            category="exact_symbol_lookup",
            answerable=True,
            expected_spans=(s_policy, s_default_policy),
            expected_files=("sentinel/config.py",),
            expected_symbols=("LedgerPolicy", "build_default_policy"),
            required_claims=("max_transfer_cents", "audit_retention_days", "retention"),
            expected_abstention=False,
        ),
        # 2. natural_language_semantic (6)
        BenchmarkQuestion(
            id="q07_sem_timing_attack",
            question=(
                "How does the codebase defend user session credential signatures "
                "against timing side-channel attacks?"
            ),
            category="natural_language_semantic",
            answerable=True,
            expected_spans=(s_hmac_verify,),
            expected_files=("sentinel/crypto_tokens.py",),
            expected_symbols=("HmacTokenIssuer.verify_session_token",),
            required_claims=("constant-time", "compare_digest"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q08_sem_burst_abuse",
            question="How are sudden bursts of repeated actor requests throttled over time?",
            category="natural_language_semantic",
            answerable=True,
            expected_spans=(s_limiter_prune, s_limiter_check),
            expected_files=("sentinel/rate_limiter.py",),
            expected_symbols=("SlidingWindowLimiter.check_allowance",),
            required_claims=("window_seconds", "RateLimitExceededError"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q09_sem_high_value_approval",
            question=(
                "What safeguard demands secondary confirmation when a financial movement "
                "reaches a high monetary limit?"
            ),
            category="natural_language_semantic",
            answerable=True,
            expected_spans=(s_policy, s_transfer_exec),
            expected_files=("sentinel/config.py", "sentinel/transfer_service.py"),
            expected_symbols=("LedgerPolicy", "TransferWorkflow.execute_transfer"),
            required_claims=("require_mfa_threshold_cents", "mfa_confirmed"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q10_sem_scrub_secrets",
            question=(
                "How are private bearer credentials removed before compliance logs "
                "are written out?"
            ),
            category="natural_language_semantic",
            answerable=True,
            expected_spans=(s_redact, s_export),
            expected_files=("sentinel/audit_exporter.py",),
            expected_symbols=("redact_sensitive_fields", "AuditTrailExporter.export_ndjson"),
            required_claims=("REDACTED", "actor_token"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q11_sem_overdraft_guard",
            question=(
                "How does the system block an outgoing payment when the sender owns "
                "fewer cents than requested?"
            ),
            category="natural_language_semantic",
            answerable=True,
            expected_spans=(s_ledger_bal, s_ledger_debit),
            expected_files=("sentinel/ledger_store.py",),
            expected_symbols=("InMemoryLedgerStore.apply_debit",),
            required_claims=("InsufficientFundsError", "available"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q12_sem_newline_serialization",
            question="How are historical money movements formatted into line-delimited JSON?",
            category="natural_language_semantic",
            answerable=True,
            expected_spans=(s_export,),
            expected_files=("sentinel/audit_exporter.py",),
            expected_symbols=("AuditTrailExporter.export_ndjson",),
            required_claims=("json.dumps", "audit_retention_days"),
            expected_abstention=False,
        ),
        # 3. algorithm_explanation (6)
        BenchmarkQuestion(
            id="q13_alg_sliding_window",
            question=(
                "Explain the retry-after calculation and stale timestamp eviction algorithm "
                "inside SlidingWindowLimiter."
            ),
            category="algorithm_explanation",
            answerable=True,
            expected_spans=(s_limiter_prune, s_limiter_check),
            expected_files=("sentinel/rate_limiter.py",),
            expected_symbols=(
                "SlidingWindowLimiter._prune_expired",
                "SlidingWindowLimiter.check_allowance",
            ),
            required_claims=("cutoff", "oldest", "retry_after"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q14_alg_transfer_legs",
            question=(
                "Explain the ordering of ceiling validation, auth verification, and debit/credit "
                "postings inside execute_transfer."
            ),
            category="algorithm_explanation",
            answerable=True,
            expected_spans=(s_transfer_exec,),
            expected_files=("sentinel/transfer_service.py",),
            expected_symbols=("TransferWorkflow.execute_transfer",),
            required_claims=("max_transfer_cents", "apply_debit", "apply_credit"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q15_alg_hmac_format",
            question=(
                "Explain how HmacTokenIssuer formats issued tokens and recomputes digests "
                "during verification."
            ),
            category="algorithm_explanation",
            answerable=True,
            expected_spans=(s_hmac_issue, s_hmac_verify),
            expected_files=("sentinel/crypto_tokens.py",),
            expected_symbols=(
                "HmacTokenIssuer.issue_session_token",
                "HmacTokenIssuer.verify_session_token",
            ),
            required_claims=("actor_id", "issued_at", "sha256"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q16_alg_redaction",
            question="Explain how redact_sensitive_fields traverses nested dictionary records.",
            category="algorithm_explanation",
            answerable=True,
            expected_spans=(s_redact,),
            expected_files=("sentinel/audit_exporter.py",),
            expected_symbols=("redact_sensitive_fields",),
            required_claims=("isinstance", "dict", "REDACTED"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q17_alg_balance_sum",
            question="Explain how InMemoryLedgerStore calculates balances and stores withdrawals.",
            category="algorithm_explanation",
            answerable=True,
            expected_spans=(s_ledger_bal, s_ledger_debit),
            expected_files=("sentinel/ledger_store.py",),
            expected_symbols=("InMemoryLedgerStore.get_balance", "InMemoryLedgerStore.apply_debit"),
            required_claims=("sum", "delta_cents", "-amount_cents"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q18_alg_retention_cutoff",
            question="Explain how AuditTrailExporter computes min_ts for retention filtering.",
            category="algorithm_explanation",
            answerable=True,
            expected_spans=(s_export,),
            expected_files=("sentinel/audit_exporter.py",),
            expected_symbols=("AuditTrailExporter.export_ndjson",),
            required_claims=("86_400", "audit_retention_days", "timestamp < min_ts"),
            expected_abstention=False,
        ),
        # 4. cross_file_dependency (6)
        BenchmarkQuestion(
            id="q19_dep_token_verifier",
            question="Which module and class does transfer_service use to verify caller tokens?",
            category="cross_file_dependency",
            answerable=True,
            expected_spans=(s_hmac_verify, s_transfer_exec),
            expected_files=("sentinel/crypto_tokens.py", "sentinel/transfer_service.py"),
            expected_symbols=("HmacTokenIssuer.verify_session_token",),
            required_claims=("HmacTokenIssuer", "verify_session_token"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q20_dep_errors",
            question=(
                "Which sentinel.errors classes are raised by crypto_tokens and ledger_store?"
            ),
            category="cross_file_dependency",
            answerable=True,
            expected_spans=(s_err_auth, s_err_funds, s_ledger_debit),
            expected_files=(
                "sentinel/errors.py",
                "sentinel/crypto_tokens.py",
                "sentinel/ledger_store.py",
            ),
            expected_symbols=("AuthorizationError", "InsufficientFundsError"),
            required_claims=("AuthorizationError", "InsufficientFundsError"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q21_dep_exporter_ledger",
            question="How does AuditTrailExporter fetch postings from InMemoryLedgerStore?",
            category="cross_file_dependency",
            answerable=True,
            expected_spans=(s_export, s_ledger_list),
            expected_files=("sentinel/audit_exporter.py", "sentinel/ledger_store.py"),
            expected_symbols=(
                "AuditTrailExporter.export_ndjson",
                "InMemoryLedgerStore.list_entries",
            ),
            required_claims=("list_entries", "account_id"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q22_dep_policy_consumers",
            question="Which services consume LedgerPolicy fields across the repository?",
            category="cross_file_dependency",
            answerable=True,
            expected_spans=(s_policy, s_transfer_exec, s_export),
            expected_files=(
                "sentinel/config.py",
                "sentinel/transfer_service.py",
                "sentinel/audit_exporter.py",
            ),
            expected_symbols=(
                "LedgerPolicy",
                "TransferWorkflow.execute_transfer",
                "AuditTrailExporter.export_ndjson",
            ),
            required_claims=("max_transfer_cents", "audit_retention_days"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q23_dep_inheritance",
            question="Show all subclasses inheriting from LedgerError and TokenIssuer.",
            category="cross_file_dependency",
            answerable=True,
            expected_spans=(
                s_err_base,
                s_err_auth,
                s_err_rate,
                s_err_funds,
                s_tok_base,
                s_hmac_cls,
            ),
            expected_files=("sentinel/errors.py", "sentinel/crypto_tokens.py"),
            expected_symbols=(
                "AuthorizationError",
                "RateLimitExceededError",
                "InsufficientFundsError",
                "HmacTokenIssuer",
            ),
            required_claims=("HmacTokenIssuer", "AuthorizationError", "InsufficientFundsError"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q24_dep_limiter_usage",
            question="Where does TransferWorkflow invoke SlidingWindowLimiter methods?",
            category="cross_file_dependency",
            answerable=True,
            expected_spans=(s_transfer_exec, s_limiter_check),
            expected_files=("sentinel/transfer_service.py", "sentinel/rate_limiter.py"),
            expected_symbols=(
                "TransferWorkflow.execute_transfer",
                "SlidingWindowLimiter.check_allowance",
            ),
            required_claims=("record_attempt", "check_allowance"),
            expected_abstention=False,
        ),
        # 5. multi_hop_flow (6)
        BenchmarkQuestion(
            id="q25_flow_execute_transfer",
            question=(
                "Trace the complete execution path when TransferWorkflow.execute_transfer runs "
                "from token verification through throttling, ledger postings, and webhooks."
            ),
            category="multi_hop_flow",
            answerable=True,
            expected_spans=(
                s_transfer_exec,
                s_hmac_verify,
                s_limiter_check,
                s_ledger_debit,
                s_ledger_credit,
            ),
            expected_files=(
                "sentinel/transfer_service.py",
                "sentinel/crypto_tokens.py",
                "sentinel/rate_limiter.py",
                "sentinel/ledger_store.py",
            ),
            expected_symbols=(
                "TransferWorkflow.execute_transfer",
                "HmacTokenIssuer.verify_session_token",
                "SlidingWindowLimiter.check_allowance",
                "InMemoryLedgerStore.apply_debit",
            ),
            required_claims=("verify_session_token", "check_allowance", "apply_debit"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q26_flow_rate_limit_breach",
            question=(
                "Trace how repeated transfer attempts trigger RateLimitExceededError."
            ),
            category="multi_hop_flow",
            answerable=True,
            expected_spans=(s_transfer_exec, s_limiter_check, s_err_rate),
            expected_files=(
                "sentinel/transfer_service.py",
                "sentinel/rate_limiter.py",
                "sentinel/errors.py",
            ),
            expected_symbols=(
                "TransferWorkflow.execute_transfer",
                "SlidingWindowLimiter.check_allowance",
                "RateLimitExceededError",
            ),
            required_claims=("record_attempt", "max_attempts", "RateLimitExceededError"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q27_flow_expired_token",
            question=(
                "Trace how an expired token fails inside HmacTokenIssuer during execute_transfer."
            ),
            category="multi_hop_flow",
            answerable=True,
            expected_spans=(s_transfer_exec, s_hmac_verify, s_err_auth),
            expected_files=(
                "sentinel/transfer_service.py",
                "sentinel/crypto_tokens.py",
                "sentinel/errors.py",
            ),
            expected_symbols=(
                "TransferWorkflow.execute_transfer",
                "HmacTokenIssuer.verify_session_token",
                "AuthorizationError",
            ),
            required_claims=("_ttl_seconds", "AuthorizationError"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q28_flow_debit_to_audit",
            question=(
                "Trace how actor_token stored on LedgerEntry is redacted later by "
                "AuditTrailExporter.export_ndjson."
            ),
            category="multi_hop_flow",
            answerable=True,
            expected_spans=(s_ledger_debit, s_ledger_list, s_export, s_redact),
            expected_files=("sentinel/ledger_store.py", "sentinel/audit_exporter.py"),
            expected_symbols=(
                "InMemoryLedgerStore.apply_debit",
                "AuditTrailExporter.export_ndjson",
                "redact_sensitive_fields",
            ),
            required_claims=("actor_token", "redact_sensitive_fields", "REDACTED"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q29_flow_dynamic_webhook",
            question=(
                "Trace how post-commit webhook plugins are dispatched after receipt creation "
                "and why hook(receipt) is dynamically bound."
            ),
            category="multi_hop_flow",
            answerable=True,
            expected_spans=(s_transfer_exec, s_transfer_hook),
            expected_files=("sentinel/transfer_service.py",),
            expected_symbols=(
                "TransferWorkflow.execute_transfer",
                "TransferWorkflow.dispatch_webhook_plugin",
            ),
            required_claims=("dispatch_webhook_plugin", "_webhook_hooks"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q30_flow_mfa_and_debit",
            question=(
                "Trace how LedgerPolicy thresholds gate both MFA enforcement and debit execution."
            ),
            category="multi_hop_flow",
            answerable=True,
            expected_spans=(s_policy, s_transfer_exec, s_ledger_debit),
            expected_files=(
                "sentinel/config.py",
                "sentinel/transfer_service.py",
                "sentinel/ledger_store.py",
            ),
            expected_symbols=("LedgerPolicy", "TransferWorkflow.execute_transfer"),
            required_claims=("require_mfa_threshold_cents", "apply_debit"),
            expected_abstention=False,
        ),
        # 6. architecture_overview (6)
        BenchmarkQuestion(
            id="q31_arch_package_exports",
            question="Summarize the exported classes and top-level architecture of sentinel.",
            category="architecture_overview",
            answerable=True,
            expected_spans=(s_init,),
            expected_files=("sentinel/__init__.py",),
            expected_symbols=(),
            required_claims=("TransferWorkflow", "AuditTrailExporter", "InMemoryLedgerStore"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q32_arch_security_boundaries",
            question=(
                "How are authentication, throttling, and secret redaction separated across modules?"
            ),
            category="architecture_overview",
            answerable=True,
            expected_spans=(s_hmac_verify, s_limiter_check, s_redact),
            expected_files=(
                "sentinel/crypto_tokens.py",
                "sentinel/rate_limiter.py",
                "sentinel/audit_exporter.py",
            ),
            expected_symbols=(
                "HmacTokenIssuer.verify_session_token",
                "SlidingWindowLimiter.check_allowance",
                "redact_sensitive_fields",
            ),
            required_claims=("HmacTokenIssuer", "SlidingWindowLimiter", "redact_sensitive_fields"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q33_arch_dynamic_calls",
            question=(
                "Which invocation inside TransferWorkflow relies on runtime dynamic callbacks?"
            ),
            category="architecture_overview",
            answerable=True,
            expected_spans=(s_transfer_hook,),
            expected_files=("sentinel/transfer_service.py",),
            expected_symbols=("TransferWorkflow.dispatch_webhook_plugin",),
            required_claims=("_webhook_hooks", "hook(receipt)"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q34_arch_error_taxonomy",
            question="How does sentinel categorize failure modes under LedgerError?",
            category="architecture_overview",
            answerable=True,
            expected_spans=(s_err_base, s_err_auth, s_err_rate, s_err_funds),
            expected_files=("sentinel/errors.py",),
            expected_symbols=(
                "LedgerError",
                "AuthorizationError",
                "RateLimitExceededError",
                "InsufficientFundsError",
            ),
            required_claims=("AUTH_REJECTED", "RATE_LIMITED", "INSUFFICIENT_FUNDS"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q35_arch_policy_wiring",
            question="How is LedgerPolicy constructed and shared across workflow and export?",
            category="architecture_overview",
            answerable=True,
            expected_spans=(s_policy, s_default_policy, s_transfer_exec, s_export),
            expected_files=(
                "sentinel/config.py",
                "sentinel/transfer_service.py",
                "sentinel/audit_exporter.py",
            ),
            expected_symbols=("LedgerPolicy", "build_default_policy"),
            required_claims=("LedgerPolicy", "audit_retention_days", "max_transfer_cents"),
            expected_abstention=False,
        ),
        BenchmarkQuestion(
            id="q36_arch_ledger_decoupling",
            question="How does AuditTrailExporter stay decoupled from debit/credit mutation logic?",
            category="architecture_overview",
            answerable=True,
            expected_spans=(s_ledger_list, s_export),
            expected_files=("sentinel/ledger_store.py", "sentinel/audit_exporter.py"),
            expected_symbols=(
                "InMemoryLedgerStore.list_entries",
                "AuditTrailExporter.export_ndjson",
            ),
            required_claims=("list_entries", "NDJSON"),
            expected_abstention=False,
        ),
        # 7. unanswerable (6)
        BenchmarkQuestion(
            id="q37_unans_kafka_consumer",
            question="Where does sentinel_ledger consume settlement events from Apache Kafka?",
            category="unanswerable",
            answerable=False,
            expected_spans=(),
            expected_files=(),
            expected_symbols=(),
            required_claims=(),
            expected_abstention=True,
        ),
        BenchmarkQuestion(
            id="q38_unans_stripe_billing",
            question="How are Stripe subscription webhooks retried inside sentinel_ledger?",
            category="unanswerable",
            answerable=False,
            expected_spans=(),
            expected_files=(),
            expected_symbols=(),
            required_claims=(),
            expected_abstention=True,
        ),
        BenchmarkQuestion(
            id="q39_unans_k8s_helm",
            question="Which Kubernetes Helm chart configures PostgreSQL read replicas here?",
            category="unanswerable",
            answerable=False,
            expected_spans=(),
            expected_files=(),
            expected_symbols=(),
            required_claims=(),
            expected_abstention=True,
        ),
        BenchmarkQuestion(
            id="q40_unans_graphql_ws",
            question="How does sentinel_ledger authenticate GraphQL WebSocket subscriptions?",
            category="unanswerable",
            answerable=False,
            expected_spans=(),
            expected_files=(),
            expected_symbols=(),
            required_claims=(),
            expected_abstention=True,
        ),
        BenchmarkQuestion(
            id="q41_unans_saml_sso",
            question="Where is SAML 2.0 XML assertion parsing implemented in this repository?",
            category="unanswerable",
            answerable=False,
            expected_spans=(),
            expected_files=(),
            expected_symbols=(),
            required_claims=(),
            expected_abstention=True,
        ),
        BenchmarkQuestion(
            id="q42_unans_celery_cron",
            question="How does sentinel_ledger schedule Celery Beat nightly batch jobs?",
            category="unanswerable",
            answerable=False,
            expected_spans=(),
            expected_files=(),
            expected_symbols=(),
            required_claims=(),
            expected_abstention=True,
        ),
    )


BENCHMARK_QUESTIONS: Final[tuple[BenchmarkQuestion, ...]] = build_benchmark_questions()
