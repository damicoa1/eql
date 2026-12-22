import { readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { localRelease } from "@/lib/config";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const host = request.headers.get("host") || "";
  if (!localRelease || !/^(localhost|127\.0\.0\.1)(:\d+)?$/.test(host)) {
    return new Response("Local download only.", { status: 404 });
  }
  try {
    const file = "eql-1.0.0.zip";
    const [archive, sums] = await Promise.all([
      readFile("../dist/" + file),
      readFile("../dist/SHA256SUMS", "utf8"),
    ]);
    const digest = createHash("sha256").update(archive).digest("hex");
    if (!sums.split("\n").includes(digest + "  " + file)) throw Error();
    return new Response(new Uint8Array(archive), {
      headers: {
        "Content-Type": "application/zip",
        "Content-Disposition": 'attachment; filename="' + file + '"',
        "Cache-Control": "private, no-store",
        "Cross-Origin-Resource-Policy": "same-origin",
      },
    });
  } catch {
    return new Response(
      "Source unavailable. Rebuild the local release and retry.",
      { status: 503 },
    );
  }
}
