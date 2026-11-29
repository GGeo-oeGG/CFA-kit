# Domain modules

One directory per domain: `auth`, `catalog`, `cart`, `orders`.

Each finished module contains:

```
<domain>/
├── models.py     # SQLAlchemy tables owned by this domain
├── schemas.py    # Pydantic request/response models
├── service.py    # business logic, no FastAPI imports
├── router.py     # HTTP layer: validation and wiring only
└── events.py     # domain events this module emits (outbox payloads)
```

Rules that keep the module boundaries honest:

- A module may import `app.core`, `app.db` and `app.events`, and may call another
  domain's **public service functions** — this is how the cart prices lines from the
  catalogue and how checkout asks the cart for its lines and reserves stock. It must not
  query another domain's tables or import its models: the owning service keeps the
  invariants, so extracting it later stays possible. The one pragmatic exception is the
  authenticated principal (`auth.models.User` / `UserRole`), which every router needs to
  type the current user.
- Functions intended for another domain say so in their docstring and are
  transaction-neutral (`get_checkout_lines`, `clear`): they read or stage writes without
  committing, and the caller's transaction decides the outcome.
- Routers stay thin: parse, call the service, return. Anything with a decision belongs
  in `service.py`, which is what the tests exercise.
- Every state change that matters to analytics writes an outbox row **in the same
  transaction**. If it is not in the outbox, it did not happen.
