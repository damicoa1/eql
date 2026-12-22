import Link from "next/link";
import { Header, Footer } from "@/components/frame";
import { Recording } from "@/components/recording";
import { Demo } from "@/components/terminal";
import { CapSet } from "@/components/cap-set";
import { Agents, Papers, Measurements } from "@/components/experiments";
import { Copy } from "@/components/actions";
import "../experiments.css";
export const metadata = { title: "Interactive examples" };

function Command({
  text,
  guide,
  label,
  requires,
}: {
  text: string;
  guide: string;
  label: string;
  requires: string;
}) {
  return (
    <div className="tileFooter">
      <div className="exampleCommand">
        <code>{text}</code>
        <Copy text={text} label={"Copy " + label + " command"} />
      </div>
      <div className="guideLine">
        <Link href={"/docs/" + guide}>
          {label} guide <span aria-hidden>↗</span>
        </Link>
        <small>{requires}</small>
      </div>
    </div>
  );
}

export default function Examples() {
  return (
    <div className="showcase">
      <Header />
      <main id="main">
        <div className="hero">
          <h1>
            Try an <em>experiment.</em>
          </h1>
          <p>
            Enter a few numbers. See the rule that fits them, then try to break
            it.
          </p>
          <div className="heroActions">
            <a href="#features">
              More examples <span>↓</span>
            </a>
            <Recording />
          </div>
        </div>
        <Demo />
        <section
          id="features"
          className="experiments"
          aria-labelledby="feature-title"
        >
          <div className="sectionIntro">
            <h2 id="feature-title">
              Borrow a trick from <em>the big labs.</em>
            </h2>
            <p>
              Google DeepMind’s{" "}
              <a href="https://deepmind.google/blog/funsearch-making-new-discoveries-in-mathematical-sciences-using-large-language-models/">
                FunSearch
              </a>{" "}
              wrote and tested programs that set new records on the cap set
              problem. You can try the same puzzle on a smaller scale, right in
              your terminal.
            </p>
          </div>
          <div className="bento">
            <section className="tile wide">
              <h3>Can you fit one more point?</h3>
              <p>
                Pick as many of these 27 points as you can without putting three
                in a line. We ran 1,080 trials on a laptop to find a better
                order for picking them. The whole thing worked offline.
              </p>
              <CapSet />
              <Command
                text="eql evolve cap-set --dimension 3 --seed 1"
                label="Evolution"
                requires="Runs offline"
                guide="evolution"
              />
            </section>
            <section className="tile">
              <h3>Get a second opinion. Or five.</h3>
              <p>
                Does squaring a positive whole number always make it bigger? Ask
                two AI agents. Two more check their work. A fifth weighs in.
              </p>
              <Agents />
              <Command
                text={
                  'eql investigate "Is n² > n for every positive integer?" --agents 2 --usage'
                }
                label="Agent"
                requires="Needs a local model"
                guide="campaigns"
              />
            </section>
            <section className="tile">
              <h3>Did someone beat you to it?</h3>
              <p>
                Every odd number above five is a sum of three primes. Sound
                familiar? Here’s why it pays to have eql search the literature
                first.
              </p>
              <Papers />
              <Command
                text={
                  'eql prior-art "Every odd integer greater than 5 is the sum of three primes."'
                }
                label="Paper search"
                requires="Uses public indexes"
                guide="papers"
              />
            </section>
            <section className="tile wide">
              <h3>Will it work on data it’s never seen?</h3>
              <p>
                eql used six noisy readings to find an equation. We kept four
                readings up our sleeve. Pick a green dot to see how close the
                prediction came.
              </p>
              <Measurements />
              <Command
                text="eql lab run --data examples/noisy-lab.json --tolerance 0.05"
                guide="lab"
                label="Equation"
                requires="Use the sample file"
              />
            </section>
          </div>
          <div className="closing">
            <h2>
              What have you been <em>wondering?</em>
            </h2>
            <p>
              Sometimes one good suggestion gets you unstuck. When Mehtaab
              Sawhney and Mark Sellke worked on{" "}
              <a href="https://openai.com/index/accelerating-science-gpt-5/">
                Erdős problem #848
              </a>
              , OpenAI’s GPT-5 suggested an estimate. They corrected it,
              tightened it up, and finished the proof.
            </p>
            <p>
              Bring your question to eql. Ask a{" "}
              <Link href="/docs/models">local model</Link> for ideas, test them
              against <Link href="/docs/data">your own data</Link>, or have{" "}
              <Link href="/docs/verification">Lean check a proof</Link>. Your{" "}
              <Link href="/docs/recovery">notebook</Link> keeps the evidence so
              you can pick up where you left off.
            </p>
            <div className="heroActions">
              <Link href="/docs/installation">
                Set up eql <span>→</span>
              </Link>
              <Link href="/try">Try it in your browser</Link>
            </div>
          </div>
        </section>
      </main>
      <Footer />
    </div>
  );
}
