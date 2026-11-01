# Authentication and authorisation

How ShopBase knows who a visitor is, and what each person may do. Everything here uses Django's
own `django.contrib.auth`, `django.contrib.sessions` and `django.contrib.admin`; the only extra
library is `argon2-cffi` (password hashing). There is no third-party auth package.

## 1. In one paragraph

ShopBase uses **server-side sessions**, not tokens. Logging in stores the user's id in a session
row in PostgreSQL, and the browser keeps only a random session id in an `HttpOnly`, `SameSite=Lax`
cookie (`Secure` in production). There is no API, so there are no API tokens or JWTs. Users log in
with their **email address** and a password hashed with **Argon2**. Repeated wrong passwords lock
that email's login for 15 minutes. What a logged-in person may do is decided in three layers:
**login required** for customer pages, **ownership** (customers only ever reach their own
addresses, cart and orders), and **Django permissions** for staff in the admin.

## 2. Authentication: who are you?

### Accounts

- Custom user model `apps.accounts.User` (D2), built on `AbstractBaseUser` + `PermissionsMixin`:
  the **email is the username**. Emails are normalised to lower case and unique
  case-insensitively, enforced by the database (`UniqueConstraint(Lower("email"))`), so
  `Jane@Example.com` and `jane@example.com` are one account even under concurrent sign-ups.
- Personal details live in `CustomerProfile` (phone number encrypted, D18), not on the user.

### Registration (`/accounts/register/`)

- `RegistrationForm` checks the input and runs Django's **password validators**: minimum length
  (8), not too similar to the email or name, not a common password, not only digits.
- The `register_user` service creates the user and profile in one transaction; the database
  constraint, not a "does it exist?" query, decides duplicates, so two simultaneous sign-ups
  cannot both succeed. The new customer is logged in straight away.
- Known trade-off: the form says when an email is already registered (needed for a usable shop),
  which reveals that the address has an account.

### Login (`/accounts/login/`)

1. `EmailAuthenticationForm` (Django's `AuthenticationForm` with an email field) first checks the
   **login throttle**, then calls Django's `authenticate()`.
2. `authenticate()` asks the project's only backend, `ThrottledModelBackend`: Django's
   `ModelBackend` (check the password hash, refuse inactive users) plus the throttle.
3. On success Django's `login()` **creates a new session id** (protection against session
   fixation), stores the user id and a hash derived from the password, and the customer's
   timezone and language are applied.
4. `?next=` after login is followed only if it points to this site (Django checks the host).

### Brute-force protection (`apps/accounts/throttle.py`)

- After **5 failed attempts for one email within 15 minutes** (`LOGIN_FAILURE_LIMIT`,
  `LOGIN_LOCKOUT_MINUTES`), the password for that email is not checked at all until the window
  has passed; the login page says so. Attempts made while locked are not counted, so the lock
  always ends.
- It is enforced in the authentication backend, so the **admin login is covered too**.
- Counted per email address, not per IP: behind the reverse proxy all requests come from the
  proxy's address. Any typed email is locked the same way, existing account or not, so the lock
  reveals nothing. Failures are stored in PostgreSQL (shared by all server processes) as a
  **SHA-256 hash of the email**, never the address itself, and old rows are deleted.
- Trade-off: someone who knows a customer's email can keep that login locked by failing on
  purpose; the lock is short and blocks only password checks.

### Passwords

- Hashed with **Argon2** (memory-hard, the recommended algorithm), the only hasher configured.
- **Change password** (`/accounts/password/`, Django's `PasswordChangeView`): the old password is
  required, the new one goes through the validators, and **every other session of the account
  ends** (sessions carry a hash derived from the password), while the current one stays.
- Passwords and other sensitive form fields are hidden from error reports
  (`sensitive_post_parameters`) and masked in logs (`RedactingFilter`, D31).

### Sessions and cookies

| Setting | Value | Why |
|---|---|---|
| Storage | Database (`django.contrib.sessions`) | The browser holds only a random id; logging out deletes the session server-side |
| Lifetime | 2 weeks (Django's default) | |
| `HttpOnly` | yes | JavaScript cannot read the session cookie |
| `SameSite` | `Lax` | The cookie is not sent with cross-site POSTs |
| `Secure` | in production | Sent over HTTPS only; HTTP redirects to HTTPS and HSTS is on (D35) |
| CSRF | `CsrfViewMiddleware`, token in every POST form, `Secure` cookie in production | Other sites cannot submit forms as the user |

- **Logout** (`/accounts/logout/`) accepts POST only, so a link or an image on another site cannot
  log someone out, and it deletes the session.
- **Deactivating** a user (`is_active = False` in the admin) ends their sessions at the next
  request and blocks login.
- `check --deploy` (Django's security review of the production settings) runs as a test.

## 3. Authorisation: what may you do?

### Roles

| Who | How recognised | May |
|---|---|---|
| Visitor | not logged in | browse products, register, log in |
| Customer | logged in | everything about their own cart, addresses, profile and orders |
| Staff | `is_staff` + permissions | the admin, limited to the permissions they were given |
| Superuser | `is_superuser` | everything, including granting rights to others |

### Customer pages: login plus ownership

- Every customer view uses `LoginRequiredMixin` (visitors are sent to the login page); adding to
  the cart sends a visitor to login and back to the product.
- **Object-level rule:** every object a customer reaches is looked up together with its owner,
  e.g. `get_object_or_404(Order, user=request.user, number=...)`. Someone else's order or
  address gives **404**, exactly like one that does not exist, so ids reveal nothing.
- State-changing actions (cancel, pay, delete address...) accept POST only, with CSRF tokens.

### Staff: Django permissions

- The admin requires `is_staff`; inside it, Django's model permissions (view / add / change /
  delete) decide each page.
- Custom permissions for the shop's own actions:

| Permission | Allows |
|---|---|
| `orders.fulfil_order` | pack, ship (with tracking number), mark delivered; bulk actions |
| `orders.cancel_paid_order` | cancel a paid order with refund; retry a failed refund |
| `reports.view_reports` | the sales and stock report pages (`/staff/reports/`) |
| `imports.run_import` | upload product import files |

- Each custom admin view checks its permission again on the server (a hidden button is not
  protection); the tests post to the URLs directly without the permission and expect 403.
- Data that changes only through the services (orders, payments, the stock ledger, carts,
  imports) is **read-only in the admin even for superusers** (`ReadOnlyModelAdmin`).
- **Granting rights is reserved to superusers**: in the user admin, staff who may edit users
  cannot change `is_staff`, `is_superuser`, groups or permissions, and cannot open, change the
  password of, or delete a superuser's account.

## 4. Not included (deliberately or not yet)

| Missing | Note |
|---|---|
| Password reset by email | Customers can change a known password; resetting a forgotten one needs the email flow (Django's `PasswordResetView` would be the way) |
| Two-factor authentication | Worth adding for staff accounts before a real launch |
| Email verification at sign-up | Registration logs in at once; nothing is shipped without paying, so a fake email harms only its owner |
| Rate limiting of registration | Only login is throttled |
| Token / API authentication | There is no API (D34) |

## 5. Where it lives

| What | File |
|---|---|
| User model, email normalisation, `FailedLogin` | `apps/accounts/models.py` |
| Login throttle | `apps/accounts/throttle.py`, `apps/accounts/backends.py`, receivers in `apps/accounts/signals.py` |
| Forms (registration, login, password validators) | `apps/accounts/forms.py` |
| Views (register, login, password change, ownership mixin) | `apps/accounts/views.py`, `apps/accounts/urls.py` |
| User admin and who may grant rights | `apps/accounts/admin.py` |
| Settings (hasher, validators, backend, cookies, HTTPS) | `config/settings/base.py`, `config/settings/prod.py` |
| Staff permissions and checks | `apps/orders/admin.py`, `apps/reports/views.py`, `apps/imports/admin.py`, `apps/common/admin.py` |
| Tests | `tests/integration/test_auth_security.py`, `test_accounts_*.py`, `test_admin_read_only.py`, `test_fulfilment_admin.py`, `test_report_pages.py`, `test_prod_settings.py` |
