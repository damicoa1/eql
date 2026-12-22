import { privacy } from "@/lib/guides";
import { Header, Footer } from "@/components/frame";
import { Article } from "@/components/article";
export const metadata = { title: "Privacy" };
export default function Page() {
  return (
    <>
      <Header active="privacy" />
      <main id="main" className="standalone">
        <Article markdown={"# Privacy\n\n" + privacy} />
      </main>
      <Footer />
    </>
  );
}
