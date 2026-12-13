/** Capture the native report canvas with the documented Desktop Bridge v2. */
import { mkdir, readFile, writeFile } from "node:fs/promises";
import net from "node:net";
import path from "node:path";

const [processId, reportDir, outputDir, width = 1920] = process.argv.slice(2);
if (!/^\d+$/.test(processId ?? "") || !reportDir || !outputDir) {
  throw new Error("Usage: node capture_pages.mjs <Desktop PID> <.Report directory> <output>");
}
const pipe = "\\\\.\\pipe\\pbi-desktop-bridge-" + processId;
const pagesDir = path.join(reportDir, "definition", "pages");
const { pageOrder } = JSON.parse(await readFile(path.join(pagesDir, "pages.json"), "utf8"));
const names = ["overview", "prices", "suppliers", "portfolio", "budget", "quality"];
if (pageOrder.length !== names.length) throw new Error("Expected the six-page Procurement project");

function capture(pageId, scale, region) {
  return new Promise((resolve, reject) => {
    const socket = net.createConnection(pipe);
    const request = Buffer.from(JSON.stringify({
      jsonrpc: "2.0", id: 1, method: "report.snapshot.capture/v2",
      params: { client: "procurement-report-validation", args: { pageId, scale, region } },
    }));
    let response = Buffer.alloc(0);
    socket.setTimeout(30000, () => socket.destroy(new Error("Desktop capture timed out")));
    socket.on("error", reject);
    socket.on("connect", () => {
      socket.write("Content-Length: " + request.length + "\r\n\r\n");
      socket.write(request);
    });
    socket.on("data", (chunk) => {
      response = Buffer.concat([response, chunk]);
      const separator = response.indexOf("\r\n\r\n");
      if (separator < 0) return;
      const length = Number(response.subarray(0, separator).toString().match(/content-length:\s*(\d+)/i)?.[1]);
      if (!Number.isFinite(length)) return socket.destroy(new Error("Invalid Desktop Bridge response"));
      const start = separator + 4;
      if (response.length < start + length) return;
      try {
        const { result, error } = JSON.parse(response.subarray(start, start + length).toString());
        if (error || result?.mimeType !== "image/png" || result?.encoding?.toLowerCase() !== "base64") {
          throw new Error(error?.message ?? "Desktop did not return a PNG");
        }
        resolve(Buffer.from(result.payload, "base64"));
      } catch (problem) {
        reject(problem);
      } finally {
        socket.end();
      }
    });
  });
}

await mkdir(outputDir, { recursive: true });
for (const [index, pageId] of pageOrder.entries()) {
  const page = JSON.parse(await readFile(path.join(pagesDir, pageId, "page.json"), "utf8"));
  const pixels = await capture(pageId, Math.max(1, Number(width) / page.width), { x: 0, y: 0, width: page.width, height: page.height });
  await writeFile(path.join(outputDir, names[index] + ".png"), pixels);
  console.log(page.displayName + ": " + pixels.readUInt32BE(16) + " × " + pixels.readUInt32BE(20));
}
