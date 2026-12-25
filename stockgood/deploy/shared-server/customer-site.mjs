// 服务器上的客户网站：下单页的网页文件放在这里，接口转给店主电脑上的 Stockgood。
// 不存任何客户资料和库存数据。只用 Node 自带的模块，不用装依赖。
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";

const DIST = process.env.CUSTOMER_SITE_DIST || "/srv/stockgood/dist";
const PORT = Number(process.env.CUSTOMER_SITE_PORT || 8012);
const SHOP_PORT = Number(process.env.CUSTOMER_SITE_SHOP_PORT || 8013); // SSH 从店主电脑转发过来的端口
const MAX_BODY = 10 * 1024 * 1024; // 客户可以粘贴整页网页源代码
const TIMEOUT_MS = 95_000; // Cloudflare 自己最多等 100 秒
const OFFLINE = "店里的电脑暂时没有连上，请过一会儿再试。";

const TYPES = { ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8", ".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png" };

function load(file) {
  const raw = fs.readFileSync(file);
  const ext = path.extname(file);
  const text = ext === ".js" || ext === ".css" || ext === ".html" || ext === ".svg";
  return { raw, gzip: text ? zlib.gzipSync(raw) : null, type: TYPES[ext] || "application/octet-stream" };
}

// 启动时全部读进内存，之后只按名字取，网址里写什么都碰不到别的文件
const index = load(path.join(DIST, "index.html"));
const assets = new Map(fs.readdirSync(path.join(DIST, "assets")).map((name) => [`/assets/${name}`, load(path.join(DIST, "assets", name))]));

const SAFE = { "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer" };

function sendFile(req, res, file, cache) {
  const gzip = file.gzip && /\bgzip\b/.test(req.headers["accept-encoding"] || "");
  const body = gzip ? file.gzip : file.raw;
  res.writeHead(200, { ...SAFE, "Content-Type": file.type, "Content-Length": body.length, "Cache-Control": cache, Vary: "Accept-Encoding", ...(gzip ? { "Content-Encoding": "gzip" } : {}) });
  res.end(req.method === "HEAD" ? undefined : body);
}

function sendJson(res, status, detail) {
  if (res.headersSent) return res.destroy();
  res.writeHead(status, { ...SAFE, "Content-Type": "application/json; charset=utf-8" });
  res.end(JSON.stringify({ detail }));
}

function forward(req, res) {
  if (Number(req.headers["content-length"] || 0) > MAX_BODY) return sendJson(res, 413, "内容太大");
  const headers = {};
  for (const name of ["accept", "accept-language", "content-type", "content-length", "transfer-encoding", "cookie", "user-agent"]) {
    if (req.headers[name]) headers[name] = req.headers[name];
  }
  headers.host = "127.0.0.1";
  // 限次按客户的真实 IP 算。这个头由 Cloudflare 填，客户自己写的会被它覆盖
  const client = req.headers["cf-connecting-ip"];
  if (client) headers["x-forwarded-for"] = client;

  const out = http.request({ host: "127.0.0.1", port: SHOP_PORT, method: req.method, path: req.url, headers, timeout: TIMEOUT_MS }, (back) => {
    const keep = { ...SAFE, "Cache-Control": "no-store" };
    for (const name of ["content-type", "content-length", "transfer-encoding", "set-cookie", "retry-after", "content-encoding"]) {
      if (back.headers[name]) keep[name] = back.headers[name];
    }
    res.writeHead(back.statusCode, keep);
    back.pipe(res);
    back.on("error", () => res.destroy());
  });
  out.on("timeout", () => out.destroy(new Error("timeout")));
  out.on("error", () => sendJson(res, 503, OFFLINE));
  res.on("close", () => out.destroy());
  let size = 0;
  req.on("data", (chunk) => {
    size += chunk.length;
    if (size > MAX_BODY) {
      sendJson(res, 413, "内容太大");
      out.destroy();
      req.destroy();
    }
  });
  req.pipe(out);
}

const server = http.createServer((req, res) => {
  const url = req.url.split("?", 1)[0];
  if (url.startsWith("/api/")) return forward(req, res);
  if (req.method !== "GET" && req.method !== "HEAD") return sendJson(res, 405, "not allowed");
  if (url === "/") return res.writeHead(302, { ...SAFE, Location: "/apply" }).end();
  if (/^\/(apply|me)\/?$/.test(url)) return sendFile(req, res, index, "no-cache");
  const asset = assets.get(url);
  if (asset) return sendFile(req, res, asset, "public, max-age=31536000, immutable");
  return sendJson(res, 404, "not found");
});
server.maxConnections = 300;
server.listen(PORT, "127.0.0.1", () => console.log(`customer site on 127.0.0.1:${PORT}, shop on ${SHOP_PORT}`));
