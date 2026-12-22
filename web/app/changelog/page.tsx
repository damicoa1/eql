import { release } from "@/lib/guides";
import { Header, Footer } from "@/components/frame";
import { Article } from "@/components/article";
export const metadata = { title: "Changelog" };
export default function Page() {
  return (
    <>
      <Header active="changelog" />
      <main id="main" className="standalone">
        <Article markdown={release} />
      </main>
      <Footer />
    </>
  );
}
