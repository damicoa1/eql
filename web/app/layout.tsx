import { GeistSans } from "geist/font/sans";
import type { Metadata } from "next";
import { GeistMono } from "geist/font/mono";
import "./globals.css";
import "./lab.css";

export const metadata: Metadata = {
  metadataBase: new URL("https://eql.sh"),
  applicationName: "eql",
  title: {
    default: "eql.sh — Local research in your terminal",
    template: "%s · eql.sh",
  },
  description:
    "An open-source scientific discovery framework. Test hypotheses, inspect evidence and reproduce experiments locally.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={GeistMono.variable + " " + GeistSans.variable}>
      <body>
        <a className="skip" href="#main">
          Skip to content
        </a>
        {children}
      </body>
    </html>
  );
}
