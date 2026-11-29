# Architecture

Two views of the same system: what talks to what, and where it runs.

- **Service interaction** is the logical view: requests, events, and the trust boundary
  between the shop and analytics.
- **Container topology** is the physical view: one Docker network, published ports,
  named volumes, and the one-shot migration.

Animated dark SVG exports of both pictures live in [`diagrams/`](diagrams/) for slides and
documents that cannot render Mermaid.

## Service interaction

```mermaid
flowchart LR
    B["Browser"] -->|"HTTP"| E["edge<br/>nginx"]
    E -->|"/"| F["frontend<br/>Next.js"]
    E -->|"/api"| A["api<br/>FastAPI"]
    E -->|"/dash/"| D["dashboard<br/>Streamlit"]

    A -->|"SQL, outbox<br/>same transaction"| P[("postgres<br/>shop")]
    A -.->|"after commit"| R["outbox relay<br/>in the api process"]
    R -.->|"poll unpublished<br/>SKIP LOCKED"| P
    R -->|"publish,<br/>wait for confirm"| M["RabbitMQ<br/>events, events.dlq"]
    M -->|"consume"| W["analytics worker<br/>dedupe on event_id"]
    W -->|"log + project"| PA[("postgres<br/>analytics")]
    D -->|"SELECT, analytics_ro"| PA

    classDef store fill:#fff7e6,stroke:#b07d2b;
    classDef broker fill:#f3ecff,stroke:#6b4fa0;
    class P,PA store;
    class M broker;
```

The important edge is the one that does **not** exist: there is no arrow from the
analytics side to `postgres (shop)`. It is a separate instance with separate credentials
and its own volume, so the worker can only see what was published as an event.

## One order, end to end

The same path as a sequence. Note that the order and its `order.created` event commit
together: the event cannot exist without the order, and the order cannot be reported
without the event.

```mermaid
sequenceDiagram
    autonumber
    actor U as Browser
    participant API as api
    participant DB as postgres (shop)
    participant RL as outbox relay
    participant MQ as RabbitMQ
    participant W as analytics worker
    participant ADB as postgres (analytics)

    U->>API: POST /api/orders (Bearer JWT)
    API->>DB: BEGIN, lock stock rows
    API->>DB: INSERT order + order_items
    API->>DB: INSERT outbox (order.created)
    API->>DB: COMMIT
    API-->>U: 201 Created

    RL->>DB: SELECT unpublished FOR UPDATE SKIP LOCKED
    RL->>MQ: publish order.created
    MQ-->>RL: publisher confirm
    RL->>DB: stamp published_at

    MQ->>W: deliver message
    W->>ADB: INSERT events, dedupe on event_id
    W-->>MQ: ack
```

`order.paid` follows the same path from `POST /api/orders/{id}/pay`; it is the only event
the worker projects into `orders_fact`, because revenue is only real once an order is
paid.

## Container topology

Nine containers, one bridge network, three published ports, three named volumes.

```mermaid
flowchart TB
    subgraph host["Docker host (Docker Desktop)"]
        subgraph net["bridge network: cfa-kit_default"]
            E["edge :80"]
            F["frontend :3000"]
            A["api :8000"]
            D["analytics-dashboard :8501"]
            P[("postgres :5432")]
            M["rabbitmq :5672"]
            W["analytics-worker"]
            PA[("postgres-analytics :5432")]
            MG["migrate (one-shot)"]
        end
        V1[("pgdata")]
        V2[("rabbitmq_data")]
        V3[("analytics_pgdata")]
        OBS["prometheus + grafana<br/>profile: observability"]
    end

    E --> F
    E --> A
    E --> D
    A --> P
    A --> M
    M --> W
    W --> PA
    D --> PA
    MG -.->|"alembic upgrade head"| P
    P --- V1
    M --- V2
    PA --- V3
    OBS -.-> A

    H1["0.0.0.0:8081"] --> E
    H2["127.0.0.1:8001"] --> A
    H3["127.0.0.1:15672"] --> M

    classDef store fill:#fff7e6,stroke:#b07d2b;
    class P,PA,V1,V2,V3 store;
    classDef optional fill:#f7f7f7,stroke:#9a9a9a,stroke-dasharray:4 3;
    class OBS,MG optional;
```

Reading the picture:

- **Only `edge` is published on all interfaces** (`8081`, or `8080` by default). The API
  and the RabbitMQ UI are bound to loopback for debugging; the databases and the
  analytics services are not published at all.
- **`migrate` is one-shot.** It runs `alembic upgrade head`, exits 0, and the API waits
  for that exit before starting. The schema is a deploy step, not an import side effect.
- **Volumes outlive containers.** `docker compose down` keeps data;
  `docker compose down -v` is the only thing that erases it, including the analytics
  role created by the init script.
- **`observability` is a profile.** Prometheus and Grafana start only with
  `--profile observability`; the rest of the stack does not depend on them.

## What each container is allowed to do

| Container | Can read | Can write | Cannot |
| --- | --- | --- | --- |
| `api` | shop DB, broker | shop DB, outbox, broker | analytics DB |
| `analytics-worker` | broker, analytics DB | analytics DB | shop DB, broker publish |
| `analytics-dashboard` | analytics DB (`analytics_ro`, `SELECT` only) | nothing | shop DB, broker |
| `frontend` | api over HTTP | nothing | databases, broker |
| `edge` | nothing | nothing | databases, broker |
