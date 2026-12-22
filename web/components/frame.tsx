import Link from "next/link";
import { localRelease, repository, sourcePath } from "@/lib/config";

export function Source() {
  return localRelease ? (
    <a href={sourcePath} download title="Download eql source ZIP">
      source
    </a>
  ) : (
    <a href={repository}>GitHub</a>
  );
}
export function Header({
  active = "",
  landing = false,
}: {
  active?: string;
  landing?: boolean;
}) {
  return (
    <header className={"bar " + (active ? "inside" : "home")}>
      <Link href="/" className="brand" aria-label="eql.sh home">
        <svg
          width="21"
          height="20"
          viewBox="0 0 21 20"
          fill="currentColor"
          aria-hidden="true"
        >
          <path d="M1 4h19v4H1zM1 12h19v4H1z" />
        </svg>
        <span>/</span>
        <b>eql</b>
      </Link>
      <nav aria-label="Main">
        {landing ? (
          <>
            <a href={repository}>GitHub</a>
            <Link href="/examples">Examples</Link>
            <Link href="/docs">Docs</Link>
            <Link className="nav-install" href="/docs/installation">
              Install eql <span aria-hidden>↗</span>
            </Link>
          </>
        ) : (
          <>
            {["docs", "cli", "lab", "try"].map((key) => (
              <Link
                key={key}
                aria-current={active === key ? "page" : undefined}
                className={"nav-" + key}
                href={
                  key === "docs" || key === "try" ? "/" + key : "/docs/" + key
                }
              >
                {key}
              </Link>
            ))}
            <Source />
            {!active && (
              <Link href="/docs/installation" className="nav-install">
                install
              </Link>
            )}
          </>
        )}
      </nav>
      {active && (
        <Link className="install-top" href="/docs/installation">
          install
        </Link>
      )}
    </header>
  );
}
export function Footer() {
  return (
    <footer>
      <Link href="/changelog">changelog</Link>
      <a href={repository}>GitHub</a>
      {localRelease && <Source />}
      <Link href="/docs">docs</Link>
      <Link href="/privacy">privacy</Link>
      <span>·</span>
      <Link href="/">eql.sh</Link>
    </footer>
  );
}
