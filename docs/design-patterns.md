# Design patterns and object-oriented design

This page describes how ShopBase uses classes and which design patterns it applies, where, and
why. Every pattern here solves a concrete problem in the shop; none was added for its own sake
(CLAUDE.md section 1). The last sections list what was reviewed and deliberately kept, and the
three improvements made after the review (Step 3.14).

## 1. The overall approach

ShopBase mixes object-oriented and functional style on purpose, choosing per job:

| Job | Shape | Why |
|---|---|---|
| Data and its rules | Django models (classes) | The framework's unit of persistence; constraints live on the model (D19) |
| Business operations | Plain functions in `services.py` | Stateless steps that run inside a transaction; a class would only hold `self` |
| Complex reads | Plain functions in `selectors.py` | Same reason; each returns a queryset or a value object |
| Input | Pydantic models (`schemas.py`) | Validated, immutable command objects (D17) |
| Results | Frozen dataclasses / Pydantic models | Value objects: no identity, no behaviour beyond a property or two |
| Variation points | `typing.Protocol` + small classes | Swappable behaviour (discounts, gateways, clock) without inheritance |
| Framework hooks | Subclasses of Django classes | Views, forms, admin, middleware, fields, logging filters |

Two rules shape the classes:

- **Composition and protocols over inheritance.** Behaviour that varies is described by a
  `Protocol` (structural typing), so an implementation needs no common base class and a test
  double is any object with the right methods. Inheritance is used where Django expects it.
- **Dependencies point one way** (CLAUDE.md section 4, enforced by
  `tests/unit/test_architecture.py`). A pattern never crosses that direction: `payments` returns
  a result object instead of calling back into `orders`.

## 2. Pattern catalogue

| Pattern | Where | Problem it solves |
|---|---|---|
| Strategy | `apps/orders/pricing.py` (discounts), `infrastructure/payments/gateways.py` (gateways) | Several interchangeable ways to compute a discount or take a payment |
| Factory | `discount_strategy_for()`, `gateway_class()` / `get_gateway()` | Choosing the strategy from data (a coupon) or configuration (`PAYMENT_GATEWAYS`) |
| Dependency injection | `clock=` and `gateway=` parameters on services | Time and the outside world are replaceable in tests |
| State machine (transition table) | `apps/common/transitions.py` (`TransitionTable`), used by `apps/orders/status.py` and `apps/shipping/services.py` | Only allowed status changes, recorded in one place |
| Command object | `apps/*/schemas.py` (`CheckoutCommand`, `PayCommand`, ...) | Services receive validated, typed input, never raw HTTP data |
| Value object / DTO | `PriceQuote`, `PaymentResult`, `CartSummary`, `TimelineStep`, report DTOs, ... | Results passed between layers without exposing models |
| Service layer and Facade | `apps/*/services.py`; `orders.services.place_order` / `pay_order` | One entry point per business operation; `orders` hides the coordination of five apps |
| Query object (selector) | `apps/*/selectors.py` | Reads with a fixed number of queries, kept out of views |
| Adapter | `EncryptedTextField`, `infrastructure/storage/images.py`, `infrastructure/database/engine.py` | Third-party libraries behind an interface shaped for the shop |
| Template method | `TestModeGateway`, `SingleFlagInlineFormSet`, `ReadOnlyModelAdmin`, Django class-based views | A fixed algorithm with one or two steps filled in by subclasses |
| Mixin | `OwnAddressMixin`, `LoginRequiredMixin` | Reusable pieces of view behaviour |
| Chain of responsibility | Middleware (`RequestIdMiddleware`, `TimezoneMiddleware`), logging filters | Each link handles one concern and passes the request (or log record) on |
| Observer | Django signals, `transaction.on_commit` callbacks | React to events without the event's source knowing who listens |
| Decorator | `transaction.atomic`, `sensitive_variables`, `method_decorator(...)` | Add behaviour around a function without changing it |
| Iterator / generator | `apps/imports/readers.py` | Stream large import files row by row |
| Exception hierarchy | `ShopBaseError` and per-app `exceptions.py` (D20) | Callers catch exactly the failures they can handle |

## 3. The patterns in detail

### 3.1 Strategy and Factory: discounts

A coupon is either a percentage or a fixed amount, and "no coupon" must behave like a discount of
zero. Each rule is one small immutable class with the same method:

```python
class DiscountStrategy(Protocol):
    def discount(self, subtotal: Decimal) -> Decimal: ...


@dataclass(frozen=True)
class PercentageDiscount:
    percent: Decimal

    def discount(self, subtotal): ...  # rounded once, half up, never above subtotal
```

`NoDiscount` is a *null object*: `quote()` always has a strategy to call, so there is no
`if coupon is None` branch in the arithmetic. The factory maps the coupon's kind to a strategy:

```python
_STRATEGIES: dict[str, Callable[[Coupon], DiscountStrategy]] = {
    Coupon.Kind.PERCENT: lambda coupon: PercentageDiscount(coupon.value),
    Coupon.Kind.FIXED: lambda coupon: FixedAmountDiscount(coupon.value),
}
```

Adding a kind means one class and one dictionary entry; `quote()` does not change (open/closed
principle). The strategies are pure functions of their input, so they are unit-tested without a
database (`tests/unit/test_discount_strategies.py`).

### 3.2 Strategy and Factory: payment gateways

`PaymentGateway` is a `Protocol` with `charge()` and `refund()`. `TestCardGateway` and
`TestWalletGateway` implement it; a real provider would be a third class. Which gateways exist is
configuration, not code:

```python
PAYMENT_GATEWAYS = {
    "test_card": {"class": "infrastructure.payments.gateways.TestCardGateway"},
    "test_wallet": {"class": "...TestWalletGateway", "options": {"balance": Decimal("500.00")}},
}
```

The factory has two steps: `gateway_class(code)` finds the configured class, and
`get_gateway(code)` builds it with its options. Listing the payment choices needs only the class
(`code`, `label`), so it never builds a gateway, whose constructor might need credentials or a
connection for a real provider. The payment service asks the factory for the gateway stored on
the payment, so `payments` never names a concrete gateway.

The two test gateways share their behaviour through `TestModeGateway`, a **template method**:
`charge()` raises for the "error" scenario, declines for "decline" or when the `_declines()`
hook says so, and approves otherwise. `TestCardGateway` only sets names; `TestWalletGateway`
adds one rule through the hook (a charge above its balance is declined). Gateways speak in their own small value objects (`ChargeRequest`,
`GatewayResponse`) and raise `GatewayError` when there is no usable answer; the payment service
translates that into a `PaymentResult`. A gateway call is made outside any database transaction
(CLAUDE.md section 6), which the narrow interface makes easy to guarantee.

### 3.3 Dependency injection: clock and gateway

Services that depend on "now" take `clock: Clock = system_clock` (D23); payment services take
`gateway=None`, meaning "ask the factory". Production code passes nothing; tests pass
`FakeClock` and `FakeGateway` from `tests/fakes/`. Because both are `Protocol`s, the fakes are not
subclasses of anything: they only need the same methods. This is constructor/parameter
injection without a container, which is all a project of this size needs.

### 3.4 State machines as transition tables

An order moves PENDING_PAYMENT -> PAID -> SHIPPED -> DELIVERED, or to CANCELLED; a shipment has
its own warehouse states (D28). Each machine is a `TransitionTable` (`apps/common/transitions.py`)
of allowed moves:

```python
TRANSITIONS = TransitionTable(
    Status,  # every status of the model
    {
        Status.PENDING_PAYMENT: {Status.PAID, Status.CANCELLED},
        Status.PAID: {Status.SHIPPED, Status.CANCELLED},
        ...
    },
)
```

The table refuses, at import time, a status it does not list or a status that does not exist,
so a typo stops the app from starting instead of silently forbidding a move. It answers
`allows(current, new)`, `table[current]` and `final_statuses`; each app keeps its own exception
and recording, because those differ.

Every change goes through one function (`change_status()`, the shipping `_move()`), which
refuses moves the table does not list (`InvalidStatusTransition`, `InvalidShipmentTransition`),
records the change (`OrderStatusHistory`) and schedules the customer email. The table is data,
so the rules are readable at a glance and tested exhaustively; the caller must hold the row lock,
so two requests cannot both start from the same old status.

### 3.5 Command objects and value objects

Forms validate HTTP input and build a Pydantic **command** (`RegistrationCommand`,
`CheckoutCommand`, `PayCommand`, `ProductRow`...); services accept only commands (D17). A command
is frozen, typed and validated once, so a service never re-checks input and can be called the
same way from a view, the admin, a management command or a test.

Results travel back as **value objects**: frozen dataclasses (`PriceQuote`, `PaymentResult`,
`ReservationResult`, `UpsertResult`, `CartSummary`, `TimelineStep`, `DeliveryAddress`) or Pydantic
models for reports (`DailySales`, `ProductSales`...). They carry data, not identity, and keep model
instances from leaking across app boundaries: `shipping` receives a `DeliveryAddress`, not an
accounts `Address`, which is what lets it stay independent of `accounts`.

### 3.6 Service layer, Facade and query objects

Each app's `services.py` is its write interface and `selectors.py` its read interface (CLAUDE.md
section 4); views stay thin. `orders.services.place_order()` and `pay_order()` are **facades**:
one call coordinates the cart, inventory, pricing, shipping and payments, in the right lock order
(order -> cart -> stock -> reservation) and in the right transaction phases. Callers see one
operation and one set of exceptions.

Selectors are **query objects**: `get_cart_summary()`, `search_products()`, `orders_with_details()`
build a query with the joins and prefetches a page needs, so the number of queries does not grow
with the number of rows (`tests/integration/test_query_counts.py`).

### 3.7 Adapters

- `EncryptedTextField` (`apps/common/fields.py`) adapts `cryptography`'s `MultiFernet` to Django's
  field interface: models declare `EncryptedTextField(...)` and read plain text, while the
  database stores tokens (D18).
- `infrastructure/storage/images.py` adapts Pillow to the shop's needs: `prepare_image(upload)`
  checks, re-encodes and renames, and raises the shop's own `InvalidImageError`.
- `infrastructure/database/engine.py` adapts Django's database settings into one cached,
  read-only SQLAlchemy engine for the reports (D30).

### 3.8 Template method and mixins

`SingleFlagInlineFormSet` (`apps/common/admin.py`) implements "at most one row may have this flag
ticked" once; subclasses only name the flag (`flag_field = "is_default"` for addresses,
`"is_primary"` for product images). In the same module, `ReadOnlyModelAdmin` and the
`ReadOnlyTabularInline` / `ReadOnlyStackedInline` pair (from `ReadOnlyInlineMixin`) declare "this
data changes only through the services" once; carts, the stock ledger, reservations,
payments, orders and import jobs use them, and `ImportJobAdmin` opens the one door it needs
(uploading). Django's class-based views and `ModelAdmin` work the same way:
the framework fixes the algorithm, the subclass overrides `form_valid()`, `get_queryset()`,
`has_change_permission()`. `OwnAddressMixin` adds "load the address from the URL, but only from the
customer's own book" to any view.

### 3.9 Chain of responsibility

Django middleware is a chain: each layer receives the request, may act, and calls the next.
`RequestIdMiddleware` (first in the chain) gives every request an ID; `TimezoneMiddleware` activates
the customer's timezone. The logging handler has its own chain of filters: `RequestIdFilter` adds
the ID to the record, `RedactingFilter` masks sensitive values, then the formatter prints.

### 3.10 Observer

- `user_logged_in` signal -> `store_timezone_on_login` (accounts), so every login path (login page,
  registration, admin) puts the timezone in the session.
- `post_delete` on `ProductImage` -> the file is deleted after the transaction commits.
- `transaction.on_commit` -> `send_status_email` (D33): the status module registers the email when
  a status changes; it runs only if the change is really saved.

The event source never imports its listeners, which keeps the dependency direction intact.

### 3.11 Decorators, generators and exceptions

- `transaction.atomic` wraps services in a transaction; `sensitive_variables` and
  `sensitive_post_parameters` hide values from error reports (D31).
- The import readers are **generators**: `read_csv()` and `read_jsonl()` yield one `RawRow` at a
  time, so a file with 100,000 rows never sits in memory (D29).
- Every project exception derives from `ShopBaseError`, and each app keeps its own in
  `exceptions.py` (D20). Subclassing expresses meaning: `CheckoutError` groups everything a
  customer can fix (`EmptyCartError`, `CouponNotUsableError`...), so the checkout view catches the
  group and shows the message. Messages are lazy translations, so `str(error)` speaks the viewer's
  language.

## 4. Reviewed and kept as they are

| Structure | Why it stays |
|---|---|
| Services are functions, not classes | They hold no state between calls; a `CheckoutService` class would only add `self` and an instantiation step |
| The engine cache is a module-level dict with a lock | One engine per database, thread-safe, explicit; `functools.cache` would hide the locking but not simplify it |
| `system_clock` is a module-level instance | A stateless default; tests pass their own clock, so it is not a hidden global dependency |
| `orders/services.py` is the largest module (about 350 lines) | It is the one place that orchestrates checkout, payment and fulfilment; splitting it would scatter the lock-order rule that ties them together |
| `TestWalletGateway` keeps a balance but a new instance is built per payment | It models a per-payment limit for test mode, which is what the test scenarios need; a real wallet's balance lives at the provider |
| Fat models are avoided | Models hold fields, constraints and small derived values (`StockItem.available`); rules that touch several models live in services |

## 5. Improvements made after the review (Step 3.14)

The review found three weak structures. All three were changed without changing behaviour; the
full check script passed afterwards (823 tests), and a deliberate mistake was planted for each
to show the new tests catch it.

| Problem | Change | Guarded by |
|---|---|---|
| Read-only admin written out five times (`cart`, `inventory`, `payments`, `orders`, `imports`); `inventory`'s base class could not be shared because other apps may not import it | `ReadOnlyModelAdmin`, `ReadOnlyInlineMixin`, `ReadOnlyTabularInline`, `ReadOnlyStackedInline` in `apps/common/admin.py`; about 60 duplicated lines removed | `tests/integration/test_admin_read_only.py`: exactly these six admins are read-only, even for a superuser (only uploading imports is allowed) |
| Two copies of the state-machine check, and nothing checking that a table lists every status | `TransitionTable` in `apps/common/transitions.py`, used by orders and shipping | `tests/unit/test_transitions.py`; a table missing a status stops the import with `No transitions listed for: ...` |
| `gateway_choices()` built every gateway to read a class-level label; both test gateways repeated the scenario logic | `gateway_class(code)` in the factory (labels read from the class); `TestModeGateway` base with a `_declines()` hook | `tests/unit/test_payment_gateways.py`: listing the choices works with a gateway whose constructor fails; the scenario tests are unchanged |
