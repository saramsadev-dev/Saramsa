"""Billing API (mounted at ``/api/billing``): Stripe checkout / portal /
subscription / webhook / cancel / resume, plus the monthly usage endpoint.

Ported from the Django ``billing/views.py`` + ``billing/urls.py``; paths,
methods, status codes and bodies are unchanged.
"""

import json
import logging

from fastapi import APIRouter, Depends
from fastapi import Response as HttpResponse
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from apis.core.error_handlers import handle_service_errors
from apis.core.request import ApiRequest, api_request
from apis.core.response import StandardResponse
from apis.db import session_scope, utcnow

from .models import BillingWebhookEvent
from .quota import (
    _resolve_active_org_id,
    get_limits_for_org,
    get_or_create_record_for_org,
)
from .services import StripeBillingService

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/usage/")
@handle_service_errors
def usage(request: ApiRequest = Depends(api_request())):
    """Return current user's monthly usage and limits."""
    user_id = str(request.user.id)
    # Resolve the org ONCE. Calling _get_or_create_record() and
    # _get_limits() separately made each resolve it independently, so this
    # endpoint issued the same `SELECT users` twice — ~360ms of pure Neon
    # round-trip wasted on every page load.
    org_id = _resolve_active_org_id(user_id)
    record = get_or_create_record_for_org(user_id, org_id)
    limits = get_limits_for_org(user_id, org_id)

    data = {
        "period": record.period,
        "usage": {
            "analysis_count": record.analysis_count,
            "work_item_gen_count": record.work_item_gen_count,
            "llm_tokens_used": record.llm_tokens_used,
        },
        "limits": limits,
    }
    return StandardResponse.success(data=data, message="Usage fetched.")


@router.post("/stripe/checkout-session/")
@handle_service_errors
def stripe_checkout_session(request: ApiRequest = Depends(api_request())):
    service = StripeBillingService()
    data = service.create_checkout_session(
        user_id=str(request.user.id),
        price_id=request.data.get("price_id"),
        success_url=request.data.get("success_url"),
        cancel_url=request.data.get("cancel_url"),
    )
    return StandardResponse.success(data=data, message="Checkout session created.")


@router.post("/stripe/portal-session/")
@handle_service_errors
def stripe_portal_session(request: ApiRequest = Depends(api_request())):
    service = StripeBillingService()
    data = service.create_billing_portal_session(
        user_id=str(request.user.id),
        return_url=request.data.get("return_url"),
    )
    return StandardResponse.success(data=data, message="Billing portal session created.")


@router.get("/stripe/subscription/")
@handle_service_errors
def stripe_subscription_status(request: ApiRequest = Depends(api_request())):
    service = StripeBillingService()
    data = service.get_subscription_status(user_id=str(request.user.id))
    return StandardResponse.success(data=data, message="Subscription status fetched.")


def _save_webhook_event(event_id: str, **fields) -> None:
    fields["updated_at"] = utcnow()
    with session_scope() as s:
        webhook_event = s.get(BillingWebhookEvent, event_id)
        for key, value in fields.items():
            setattr(webhook_event, key, value)


def _process_webhook(payload: bytes, signature: str) -> HttpResponse:
    service = StripeBillingService()

    try:
        event = service.verify_webhook_event(payload, signature)
    except Exception as e:
        logger.warning("Invalid Stripe webhook signature/payload: %s", e)
        return HttpResponse(status_code=400)

    event_id = str(event.get("id") or "")
    if not event_id:
        return HttpResponse(status_code=400)

    event_type = str(event.get("type") or "")
    event_payload = event if isinstance(event, dict) else json.loads(json.dumps(event))

    # get_or_create keyed on the Stripe event id (the primary key): a replayed
    # event that was already processed is acknowledged without re-running it.
    with session_scope() as s:
        created = s.execute(
            pg_insert(BillingWebhookEvent)
            .values(
                stripe_event_id=event_id,
                event_type=event_type,
                payload=event_payload,
                livemode=bool(event.get("livemode")),
                processed=False,
            )
            .on_conflict_do_nothing(index_elements=["stripe_event_id"])
            .returning(BillingWebhookEvent.stripe_event_id)
        ).first() is not None
        already_processed = s.scalar(
            select(BillingWebhookEvent.processed).where(BillingWebhookEvent.stripe_event_id == event_id)
        )

    if not created and already_processed:
        return HttpResponse(status_code=200)

    try:
        service.process_event(event)
        _save_webhook_event(
            event_id,
            event_type=event_type,
            payload=event_payload,
            livemode=bool(event.get("livemode")),
            processed=True,
            error_message="",
            processed_at=utcnow(),
        )
    except Exception as e:
        logger.exception("Failed to process Stripe webhook", extra={"event_type": event_type})
        _save_webhook_event(
            event_id,
            event_type=event_type,
            payload=event_payload,
            livemode=bool(event.get("livemode")),
            processed=False,
            error_message=str(e),
        )
        return HttpResponse(status_code=500)

    return HttpResponse(status_code=200)


@router.post("/stripe/webhook/")
async def stripe_webhook(request: ApiRequest = Depends(api_request(auth="none", throttles=[]))):
    # Signature verification needs the exact bytes Stripe signed.
    payload = await request.raw.body()
    signature = request.META.get("HTTP_STRIPE_SIGNATURE", "")
    from starlette.concurrency import run_in_threadpool

    return await run_in_threadpool(_process_webhook, payload, signature)


# The Django view was a plain function that answered every other method with an
# empty 405 (no Allow header, no problem+json body).
@router.api_route("/stripe/webhook/", methods=["GET", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def stripe_webhook_method_not_allowed():
    return HttpResponse(status_code=405)


@router.post("/cancel-subscription/")
@handle_service_errors
def cancel_subscription(request: ApiRequest = Depends(api_request())):
    service = StripeBillingService()
    data = service.cancel_subscription(user_id=str(request.user.id))
    return StandardResponse.success(data=data, message="Subscription will cancel at the end of the billing period.")


@router.post("/resume-subscription/")
@handle_service_errors
def resume_subscription(request: ApiRequest = Depends(api_request())):
    service = StripeBillingService()
    data = service.resume_subscription(user_id=str(request.user.id))
    return StandardResponse.success(data=data, message="Subscription resumed successfully.")
