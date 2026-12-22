import Link from "next/link";
import { notFound } from "next/navigation";
import { guides, menu } from "@/lib/guides";
import { Header, Footer } from "@/components/frame";
import { Browse, Sidebar, Outline } from "@/components/navigation";
import { Article } from "@/components/article";
import { Copy } from "@/components/actions";

type Props = { params: Promise<{ slug?: string[] }> };
export function generateStaticParams() {
  return guides.map(({ key }) => ({ slug: key ? [key] : [] }));
}
async function current({ params }: Props) {
  const key = (await params).slug?.join("/") || "";
  return guides.find((page) => page.key === key) ?? notFound();
}
export async function generateMetadata(props: Props) {
  return { title: (await current(props)).title };
}
export default async function Docs(props: Props) {
  const page = await current(props);
  const markdown = "# " + page.title + "\n\n" + page.content;
  const index = guides.indexOf(page);
  const prev = guides[index - 1],
    next = guides[index + 1];
  return (
    <>
      <Header
        active={
          page.key === "cli" ? "cli" : page.group === "eql lab" ? "lab" : "docs"
        }
      />
      <Browse items={menu} active={page.key} markdown={markdown} />
      <main className="docs" id="main">
        <Sidebar items={menu} active={page.key} />
        <div className="guide">
          <Copy className="copy-page" text={markdown} label="Copy for LLM" />
          <Article markdown={markdown} />
          <nav className="pager" aria-label="More guides">
            {prev && <Link href={prev.href}>← {prev.title}</Link>}
            {next && <Link href={next.href}>{next.title} →</Link>}
          </nav>
        </div>
        <Outline headings={page.headings} />
      </main>
      <Footer />
    </>
  );
}
