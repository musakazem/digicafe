"""Thin wrapper around pybkash (bKash Tokenized Checkout).

The rest of the app talks to `get_gateway()` and the small result types below, never to
pybkash directly, so tests can swap in a fake gateway and another provider can be added
later behind the same methods.
"""
from dataclasses import dataclass
from decimal import Decimal
from functools import cache

import httpx
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from pybkash import APIError, Client, Token


class GatewayError(Exception):
    """The gateway refused the request or could not be reached."""


@dataclass(frozen=True)
class CheckoutSession:
    payment_id: str
    redirect_url: str  # send the student here to approve the payment


@dataclass(frozen=True)
class PaymentResult:
    payment_id: str
    status: str  # bKash transactionStatus: 'Completed', 'Initiated', 'Failed', ...
    trx_id: str = ''
    customer_msisdn: str = ''
    message: str = ''

    @property
    def is_complete(self) -> bool:
        return self.status.upper() == 'COMPLETED'


@dataclass(frozen=True)
class RefundResult:
    refund_trx_id: str
    status: str

    @property
    def is_complete(self) -> bool:
        return self.status.upper() == 'COMPLETED'


class BkashGateway:
    def __init__(self, *, username, password, app_key, app_secret, sandbox=True, redis_url=None, timeout=30):
        # Token caches the grant token in memory (or in Redis, shared across workers).
        token = Token(username, password, app_key, app_secret, sandbox=sandbox, redis_url=redis_url)
        self._client = Client(token, timeout=timeout)

    def _call(self, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except APIError as exc:
            raise GatewayError(f'bKash: {exc.message} ({exc.status_code})') from exc
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise GatewayError(f'bKash request failed: {exc}') from exc

    def create_payment(self, *, amount: Decimal, payer_reference: str, invoice_number: str,
                       callback_url: str) -> CheckoutSession:
        created = self._call(
            self._client.create_payment,
            callback_url=callback_url,
            payer_reference=payer_reference,
            amount=float(amount),
            invoice_number=invoice_number,
        )
        return CheckoutSession(payment_id=created.payment_id, redirect_url=created.bkash_url)

    def execute_payment(self, payment_id: str) -> PaymentResult:
        executed = self._call(self._client.execute_payment, payment_id)
        return PaymentResult(
            payment_id=executed.payment_id,
            status=executed.transaction_status,
            trx_id=executed.trx_id or '',
            customer_msisdn=executed.customer_msisdn or '',
            message=executed.status_message,
        )

    def query_payment(self, payment_id: str) -> PaymentResult:
        # pybkash's query result has no trxID; use search_trx if you need it later.
        queried = self._call(self._client.query_payment, payment_id)
        return PaymentResult(
            payment_id=queried.payment_id,
            status=queried.transaction_status,
            message=queried.status_message,
        )

    def refund(self, *, payment_id: str, trx_id: str, amount: Decimal, reason: str = '') -> RefundResult:
        refunded = self._call(
            self._client.execute_refund, payment_id, trx_id, float(amount), reason=reason or None
        )
        return RefundResult(refund_trx_id=refunded.refund_trx_id, status=refunded.transaction_status)


@cache
def get_gateway() -> BkashGateway:
    """One gateway per process, so the bKash grant token is reused between requests."""
    config = settings.BKASH
    missing = [key for key in ('USERNAME', 'PASSWORD', 'APP_KEY', 'APP_SECRET') if not config.get(key)]
    if missing:
        raise ImproperlyConfigured(f'bKash is not configured; set BKASH_{", BKASH_".join(missing)} in .env.')
    return BkashGateway(
        username=config['USERNAME'],
        password=config['PASSWORD'],
        app_key=config['APP_KEY'],
        app_secret=config['APP_SECRET'],
        sandbox=config['SANDBOX'],
        redis_url=config.get('REDIS_URL'),
    )
