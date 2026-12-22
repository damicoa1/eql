import { Header } from "@/components/frame";
import { Terminal } from "@/components/terminal";
export const metadata = { title: "Try eql" };
export default function Try() {
  return (
    <>
      <Header active="try" />
      <main id="main">
        <Terminal full />
      </main>
    </>
  );
}
