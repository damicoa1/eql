# eql.sh

The Next.js App Router site for eql.sh. The web demo runs a small equation fitter in the browser. The MIT-licensed CLI installs the `eql` executable directly. From this directory, use Node 22.13+ with npm.

```sh
npm ci
npm run dev
```

The development server binds to loopback. Run `npm run dev -- --port 3100` to use port 3100. Local development exposes the reviewed ZIP from the parent repository's `dist/` directory after checking its SHA-256 digest. Run `python3 tools/release.py` from the repository root if that archive needs rebuilding.

## Release boundaries

The ordinary `npm run build` and `npm start` flow does not enable source downloads. The explicit `npm run preview` flow builds and starts a local production preview with the download enabled. Hosted Vercel builds disable the download route and link to the versioned GitHub source archive. Deploy this directory to the Vercel project `eql` for `eql.sh`. Restart the development server after refreshing the Markdown snapshot. Deploy only the web directory. Keep local notebooks, release files and credentials outside the deployment. No environment variables or database are required for the website.

## Content

- `npm run sync` refreshes the handbook, release notes and linked examples from the parent project. Review the resulting files before including them in a build.
- `lib/guides.ts` maps the handbook to guide pages and checks cross-references. Edit the short introductory guides in `content/`.
- The homepage and /try terminal use the same browser-only equation fitter, simulated probe and recorded team replay. Three.js renders a depth-dependent particle field when WebGL 2 is available. The planet and atmosphere are procedural. Rebuild the static background with `node scripts/render-horizon.mjs` after changing its lighting. The scene respects reduced motion and includes a pause control. No shell commands or model requests are executed.

The homepage keeps the original planetary horizon behind the interactive terminal. Use the terminal’s mint green (`--signal`) for site accents, charts, and processor lighting. Mark conflicts with hollow points. The processor belongs with the DeepMind story below it. Regenerate the 17-part, 9,884-triangle model with Blender in a fresh background process using `--background --factory-startup --python-exit-code 1 -P scripts/processor.py`. The QA warnings for touching faces are intentional. The sealed pieces must separate cleanly in the exploded view. The model measures 4.45 × 4.45 × 0.896 scene units before the browser adds contacts and surface details.

The Rust example in `public/examples/pairs.rs` counts unique pairs, not wall time. Run the commands in its header to regenerate the CSV. The wafer data is synthetic. Check both CSVs with `eql explore` after changes. The gravity simulation uses seed 23. The swarm builder generates a quoted POSIX command for local use. Its default preview only requests an agent plan.

The interactive examples at /examples pair copyable CLI commands with browser demonstrations. The 3D cap set rebuilds the first and winning priority rules from `eql evolve cap-set --dimension 3 --seed 1` and checks every triple. The agent diagram reuses the recorded team, the paper comparison links to two selected arXiv records, and the graph uses the frozen equation from `eql lab run --data examples/noisy-lab.json --tolerance 0.05`. Recheck the equation and training rows if the example data changes.

## Checks

Run `npm run lint`, `npm test` and `npm run build`. Check the homepage, a mobile Browse search, a copy button and a notebook guide after editing navigation or styles.
