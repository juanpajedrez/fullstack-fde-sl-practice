"""The HTTP API. Run it with `uv run fullstack-fde-sl-practice serve`."""

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .auth import AuthError, check_secret, verify_token
from .config import Settings
from .models import AuditEntry, Quote, RoutingStatus, State
from .reference_data import ReferenceData
from .services.decisions import (
    Decision,
    DecisionService,
    NotAssigned,
    NotPending,
    QuoteNotFound,
)
from .store import Store


class QuoteSummary(BaseModel):
    draft_id: str
    customer_id: str
    status: RoutingStatus
    state: State
    net_total: float | None
    effective_discount_pct: float | None
    waiting_for: str | None


class QuoteDetail(Quote):
    waiting_for: str | None
    audit_log: list[AuditEntry]


class DecisionRequest(BaseModel):
    comment: str | None = Field(default=None, max_length=2000)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    check_secret(settings.auth_secret)
    approvers = ReferenceData.load(settings.reporting_db).approvers
    store = Store(settings.db_path)
    decisions = DecisionService(store)
    bearer = HTTPBearer(auto_error=False)
    app = FastAPI(title="Ridgeline Quote Approvals")

    def current_user(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> str:
        try:
            if credentials is None:
                raise AuthError("missing bearer token")
            user_id = verify_token(settings.auth_secret, credentials.credentials)
            if user_id not in approvers:
                raise AuthError("unknown user")
        except AuthError as e:
            raise HTTPException(401, str(e), headers={"WWW-Authenticate": "Bearer"}) from e
        return user_id

    User = Annotated[str, Depends(current_user)]

    def detail(quote: Quote) -> QuoteDetail:
        return QuoteDetail(
            **quote.model_dump(),
            waiting_for=quote.assignee,
            audit_log=store.audit(quote.draft_id),
        )

    @app.exception_handler(QuoteNotFound)
    @app.exception_handler(NotAssigned)
    @app.exception_handler(NotPending)
    def decision_error(_: Request, e: Exception) -> JSONResponse:
        code = {QuoteNotFound: 404, NotAssigned: 403, NotPending: 409}[type(e)]
        return JSONResponse({"detail": str(e)}, status_code=code)

    @app.get("/quotes")
    def list_quotes() -> list[QuoteSummary]:
        return [QuoteSummary(**q.model_dump(), waiting_for=q.assignee) for q in store.all()]

    @app.get("/quotes/{draft_id}")
    def get_quote(draft_id: str) -> QuoteDetail:
        quote = store.get(draft_id)
        if quote is None:
            raise QuoteNotFound(f"quote {draft_id} not found")
        return detail(quote)

    @app.post("/quotes/{draft_id}/approve")
    def approve(draft_id: str, user: User, body: DecisionRequest | None = None) -> QuoteDetail:
        comment = body.comment if body else None
        return detail(decisions.decide(draft_id, user, Decision.APPROVE, comment))

    @app.post("/quotes/{draft_id}/reject")
    def reject(draft_id: str, user: User, body: DecisionRequest | None = None) -> QuoteDetail:
        comment = body.comment if body else None
        return detail(decisions.decide(draft_id, user, Decision.REJECT, comment))

    return app
