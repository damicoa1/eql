import type { MetadataRoute } from "next";
import { guides } from "@/lib/guides";

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    "/",
    "/try",
    "/examples",
    "/changelog",
    "/privacy",
    ...guides.map((g) => g.href),
  ].map((path) => ({ url: new URL(path, "https://eql.sh").href }));
}
