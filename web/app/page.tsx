import Link from "next/link";
import { Header, Footer } from "@/components/frame";
import { Demo } from "@/components/terminal";
import { Processor } from "@/components/processor";
import { Recording } from "@/components/recording";
import { readFileSync } from "node:fs";
import { Swarm } from "@/components/swarm";
import "./home.css";

export default function Home() {
  const counts = readFileSync("public/examples/wafers.csv", "utf8")
    .trim()
    .split("\n")
    .slice(1)
    .map((row) => Number(row.split(",")[1]));
  return (
    <div className="showcase landing">
      <Header landing />
      <main id="main">
        <div className="hero">
          <h1>
            A research team in your <em>terminal.</em>
          </h1>
          <p>
            eql is an open-source scientific discovery framework. Run experiments
            locally, inspect the evidence and reproduce the results.
          </p>
          <div className="heroActions">
            <a href="#swarm">
              Build a swarm <span aria-hidden>↓</span>
            </a>
            <Recording />
          </div>
        </div>
        <Demo />
        <section className="milestone">
          <div className="story">
            <h2>A record stood for 56 years. AI beat it by one.</h2>
            <p>
              For decades, the best known way to multiply two 4×4 grids of
              complex numbers took 49 multiplications. In 2025,{" "}
              <a href="https://deepmind.google/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/">
                Google DeepMind’s AlphaEvolve ↗
              </a>{" "}
              found a way to do it in 48.
            </p>
            <p>
              The same AI helped simplify a circuit in a Google chip. The idea
              behind both wins is simple. Try lots of approaches and give each
              one a test it can fail.
            </p>
            <a className="replayLink" href="#features">
              See what eql can test on your laptop ↓
            </a>
          </div>
          <Processor />
        </section>
        <Swarm counts={counts} />
        <div className="workbenchLink">
          <h2>Already have a question?</h2>
          <Link href="/docs/installation">Install eql →</Link>
          <Link href="/examples">More interactive examples →</Link>
        </div>
      </main>
      <Footer />
    </div>
  );
}
