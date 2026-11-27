import { QueuePage } from "./QueuePage";
import { type Route, useRoute } from "./route";

export function App() {
  const route = useRoute();
  return (
    <>
      <header className="header">
        <a className="brand" href="#/">
          UnderCover
        </a>
        <span className="tagline">Claims desk</span>
        <nav className="nav" aria-label="Main">
          <a
            href="#/"
            aria-current={route.page === "queue" ? "page" : undefined}
          >
            Queue
          </a>
          <a
            href="#/instructions"
            aria-current={route.page === "instructions" ? "page" : undefined}
          >
            Instructions
          </a>
        </nav>
      </header>
      <main className="page">
        <Page route={route} />
      </main>
    </>
  );
}

function Page({ route }: Readonly<{ route: Route }>) {
  switch (route.page) {
    case "claim":
      return <h1 className="mono">{route.claimId}</h1>;
    case "instructions":
      return <h1>Agent instructions</h1>;
    default:
      return <QueuePage />;
  }
}
