import { readFileSync } from "node:fs";
import path from "node:path";
import { localRelease, repository, sourcePath } from "./config";

function read(file: string) {
  return readFileSync(
    path.join(process.cwd(), "content", file + ".md"),
    "utf8",
  ).trim();
}
export function slug(text: string) {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
}

// The handbook uses the source launcher. Web examples use the installed command.
function forWebsite(markdown: string) {
  return markdown.replace(/\.\/eql\b/g, "eql");
}

const manual = read("handbook");
function extract(heading: string, end?: string) {
  const start = manual.indexOf("\n" + heading + "\n");
  if (start === -1) throw Error("Guide heading missing " + heading);
  const tail = manual.slice(start + heading.length + 2);
  const stop = end ? tail.indexOf("\n" + end + "\n") : tail.search(/\n## /);
  if (end && stop < 0) throw Error("End heading missing " + end);
  return (stop < 0 ? tail : tail.slice(0, stop))
    .trim()
    .replace(/^###(#+)? /gm, (_, marks) => "##" + (marks || "") + " ")
    .replace(/\]\(examples\//g, "](/examples/")
    .replace(/\]\(\.agents\/[^)]+\)/g, "](/docs/installation#source)")
    .replace(/\]\(RELEASE.md\)/g, "](/changelog)");
}

const source = localRelease
  ? "[Download the local eql archive](" + sourcePath + ")."
  : `[Download eql 1.0.0](${repository}/archive/refs/tags/v1.0.0.zip) or [inspect the source on GitHub](${repository}). The MIT license lets you use, modify and share eql.`;
const sections = [
  [
    "getting started",
    [
      ["", "Quick start", read("quick")],
      [
        "installation",
        "Installation",
        read("install").replace("SOURCE_LINK", source),
      ],
      [
        "models",
        "Local models",
        "## Quick start for agents",
        "### Optional research evolution",
      ],
      ["cli", "CLI reference", read("cli")],
    ],
  ],
  [
    "using eql",
    [
      ["research", "Research a question", "## Research one question"],
      ["papers", "Paper search", "## Check a discovery in the terminal"],
      ["campaigns", "Campaigns", "## Run a research campaign"],
      ["memory", "Research memory", "## Remember earlier investigations"],
      ["skill", "Portable skill", "## Start an investigation"],
      ["evidence", "Inspect evidence", "## Inspect the evidence"],
      ["recovery", "Backup and restore", "### Check and recover a notebook"],
    ],
  ],
  [
    "research agents",
    [
      [
        "usage",
        "Usage and costs",
        "### Inspect agents and costs",
        "### Evaluate individual contributions",
      ],
      [
        "contributions",
        "Agent contributions",
        "### Evaluate individual contributions",
      ],
      [
        "evaluation",
        "Agent evaluation",
        "### Agent evaluation lab",
        "### Optional adaptive agent selection",
      ],
      [
        "adaptive",
        "Adaptive selection",
        "### Optional adaptive agent selection",
        "### Inspect agents and costs",
      ],
      [
        "red-team",
        "Red team",
        "### Optional red team",
        "### Agent evaluation lab",
      ],
      [
        "tournaments",
        "Tournaments",
        "### Optional research tournaments",
        "### Optional red team",
      ],
      [
        "generations",
        "Generations",
        "### Optional research evolution",
        "### Optional research tournaments",
      ],
      [
        "teams",
        "Solo vs. team",
        "### Compare a solo model with a research team",
        "### Check and recover a notebook",
      ],
    ],
  ],
  [
    "data",
    [
      [
        "data",
        "Local files",
        "## Work with local data",
        "### Import from GitHub",
      ],
      [
        "github",
        "GitHub",
        "### Import from GitHub",
        "### Import from cloud storage and databases",
      ],
      [
        "connectors",
        "Cloud and databases",
        "### Import from cloud storage and databases",
        "### Supported inputs",
      ],
      ["formats", "Formats and limits", "### Supported inputs"],
      ["explore", "Explore a dataset", "## Explore a dataset"],
      ["loops", "Experiment loops", "## Run an autonomous experiment loop"],
    ],
  ],
  [
    "eql lab",
    [
      ["lab", "Hidden equations", "## Discover a hidden equation"],
      ["measurements", "Next measurement", "## Choose the next measurement"],
      ["evolution", "Evolve a solution", "## Evolve a solution"],
      ["example", "Cap-set example", "## Run the scripted cap-set example"],
      ["benchmarks", "Benchmarks", "## Measure eql"],
    ],
  ],
  [
    "formal proofs",
    [
      ["verification", "Verify a theorem", "## Verify a theorem"],
      ["proofs", "Proof search", "## Find and refine a proof"],
      ["lemmas", "Lemma library", "## Discover and reuse a lemma"],
      ["decompose", "Decomposition", "## Break a theorem into lemmas"],
    ],
  ],
  ["project", [["tests", "Test suite", "## Verify the project"]]],
] as const;
const raw = sections.flatMap(([group, items]) =>
  items.map((item) => {
    const [key, title, body, end] = item;
    const fromManual = /^#{2,3} /.test(body);
    const content = fromManual ? forWebsite(extract(body, end)) : body;
    const href = key ? "/docs/" + key : "/docs";
    const headings = [...content.matchAll(/^## (.+)$/gm)].map(([, text]) => ({
      text,
      id: slug(text),
    }));
    return {
      key,
      title,
      group,
      href,
      content,
      headings,
      anchor: fromManual ? slug(body.replace(/^#+ /, "")) : key,
    };
  }),
);
const anchors = new Map<string, string>();
for (const page of raw) {
  anchors.set(page.anchor, page.href);
  for (const h of page.headings) anchors.set(h.id, page.href + "#" + h.id);
}
export const guides = raw.map((page) => ({
  ...page,
  content: page.content.replace(/\]\(#([\w-]+)\)/g, (_, key) => {
    const url = anchors.get(key);
    if (!url) throw Error("Broken guide anchor " + key);
    return "](" + url + ")";
  }),
}));
export const menu = guides.map(({ title, href, group, key }) => ({
  title,
  href,
  group,
  key,
}));
export const privacy = read("privacy");
export const release = forWebsite(read("release"))
  .split("## Build and verify")[0]
  .replace("](HANDBOOK.md#eql-10-quick-start)", "](/docs)");
