import { Children, isValidElement, type ReactNode } from "react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import { slug } from "@/lib/guides";
import { Copy } from "./actions";
function plain(node: ReactNode): string {
  return Children.toArray(node)
    .map((n) =>
      isValidElement<{ children: ReactNode }>(n)
        ? plain(n.props.children)
        : String(n),
    )
    .join("");
}
export function Article({ markdown }: { markdown: string }) {
  return (
    <article>
      <Markdown
        remarkPlugins={[gfm]}
        components={{
          h2: ({ children }) => <h2 id={slug(plain(children))}>{children}</h2>,
          h3: ({ children }) => <h3 id={slug(plain(children))}>{children}</h3>,
          table: ({ children }) => (
            <div className="data-table">
              <table>{children}</table>
            </div>
          ),
          pre: ({ children }) => {
            const code = plain(children).trimEnd();
            if (
              isValidElement<{ className: string }>(children) &&
              children.props.className === "language-install"
            ) {
              return (
                <div className="command">
                  <span>$</span>
                  <code>{code}</code>
                  <Copy text={code} label="Copy command" />
                </div>
              );
            }
            return (
              <div className="code-block">
                <pre>{children}</pre>
                <Copy text={code} label="Copy code" />
              </div>
            );
          },
        }}
      >
        {markdown}
      </Markdown>
    </article>
  );
}
