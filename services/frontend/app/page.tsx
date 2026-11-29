// Серверный компонент: fetch ниже выполняется внутри контейнера, поэтому он должен
// использовать имя сервиса (API_INTERNAL_URL), а не localhost. Браузерные запросы идут
// на NEXT_PUBLIC_API_URL (`/api`) через edge-прокси.

type ApiHealth = { status: string; service: string; version: string };

async function getApiHealth(): Promise<{ ok: boolean; detail: string }> {
  const base = process.env.API_INTERNAL_URL ?? "http://localhost:8000";
  try {
    const res = await fetch(`${base}/health`, { cache: "no-store" });
    if (!res.ok) return { ok: false, detail: `HTTP ${res.status}` };
    const body = (await res.json()) as ApiHealth;
    return { ok: true, detail: `${body.service} v${body.version}` };
  } catch (error) {
    return { ok: false, detail: error instanceof Error ? error.message : "unreachable" };
  }
}

export default async function Home() {
  const api = await getApiHealth();

  return (
    <main className="shell">
      <p className="eyebrow">Container · Frontend · API</p>
      <h1>CFA kit</h1>
      <p className="lead">
        A catalogue, a cart and an order flow, wired together by events. The storefront is a
        separate service: it talks to the API only over HTTP.
      </p>

      <section className="status">
        <h2>Service status</h2>
        <ul>
          <li>
            <span>frontend</span>
            <strong className="ok">up</strong>
          </li>
          <li>
            <span>api</span>
            <strong className={api.ok ? "ok" : "fail"}>{api.detail}</strong>
          </li>
        </ul>
      </section>

      <nav className="links">
        <a href="/api/docs">API docs</a>
        <a href="/dash/">Analytics dashboard</a>
        <a href="http://localhost:15672">RabbitMQ management</a>
      </nav>

      <p className="note">
        The catalogue, cart and checkout API is live. This page is still a wiring check; the
        storefront UI is a later milestone, so use <a href="/api/docs">the API docs</a> until
        then.
      </p>
    </main>
  );
}
