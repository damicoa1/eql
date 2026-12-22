import Link from "next/link";
import { Header } from "@/components/frame";
export default function Missing() {
  return (
    <>
      <Header active="docs" />
      <main id="main" className="standalone">
        <article>
          <h1>Page not found</h1>
          <p>
            Return to the <Link href="/docs">guides</Link> or the{" "}
            <Link href="/">homepage</Link>.
          </p>
        </article>
      </main>
    </>
  );
}
