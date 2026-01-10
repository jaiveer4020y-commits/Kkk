export const config = {
  runtime: "nodejs",
};

import crypto from "crypto";

/* ─────────────────────────────────────────────── */
/* CONFIG */
/* ─────────────────────────────────────────────── */

const USER_AGENT =
  "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36";

const KEY_HEX = "6b69656d7469656e6d75613931316361";
const IV_HEX = "313233343536373839306f6975797472";

const DOMAIN = "https://watchout.rpmvid.com";

/* ─────────────────────────────────────────────── */
/* HELPERS */
/* ─────────────────────────────────────────────── */

async function getVideoId(title) {
  try {
    const encoded = encodeURIComponent(title);
    const url = `https://hlsworker.watchoutofficial2006.workers.dev/?title=${encoded}`;

    const res = await fetch(url, {
      headers: { "User-Agent": USER_AGENT },
    });

    const data = await res.json();
    return data?.result?.files?.[0]?.file_code || null;
  } catch {
    return null;
  }
}

function decryptAES(hexData) {
  const key = Buffer.from(KEY_HEX, "hex");
  const iv = Buffer.from(IV_HEX, "hex");
  const encrypted = Buffer.from(hexData, "hex");

  const decipher = crypto.createDecipheriv("aes-128-cbc", key, iv);
  let decrypted = decipher.update(encrypted);
  decrypted = Buffer.concat([decrypted, decipher.final()]);

  return JSON.parse(decrypted.toString());
}

async function extractM3U8(videoId) {
  const apiUrl = `${DOMAIN}/api/v1/video?id=${videoId}`;

  const res = await fetch(apiUrl, {
    headers: {
      Referer: DOMAIN,
      "User-Agent": USER_AGENT,
    },
  });

  const encrypted = await res.text();
  const data = decryptAES(encrypted);

  return data?.source || null;
}

function rewriteM3U8(text, base) {
  const proxy = (url) =>
    `/api?proxy=1&url=${encodeURIComponent(url)}`;

  text = text.replace(/URI="([^"]+)"/g, (_, p1) =>
    `URI="${proxy(new URL(p1, base).href)}"`
  );

  text = text.replace(
    /^(?!#)(.*\.(m3u8|ts|m4s)(\?.*)?)$/gm,
    (m) => proxy(new URL(m, base).href)
  );

  return text;
}

/* ─────────────────────────────────────────────── */
/* MAIN HANDLER */
/* ─────────────────────────────────────────────── */

export default async function handler(req, res) {
  try {
    // CORS
    res.setHeader("Access-Control-Allow-Origin", "*");
    res.setHeader("Access-Control-Allow-Methods", "GET, OPTIONS");
    res.setHeader("Access-Control-Allow-Headers", "*");

    if (req.method === "OPTIONS") {
      return res.status(204).end();
    }

    /* ───────────── PROXY MODE ───────────── */
    if (req.query.proxy && req.query.url) {
      const target = decodeURIComponent(req.query.url);

      const response = await fetch(target, {
        headers: {
          Referer: DOMAIN,
          Origin: DOMAIN,
          "User-Agent": USER_AGENT,
        },
      });

      const contentType = response.headers.get("content-type") || "";
      const base = target.substring(0, target.lastIndexOf("/") + 1);

      if (contentType.includes("mpegurl")) {
        let text = await response.text();
        text = rewriteM3U8(text, base);
        res.setHeader("Content-Type", "application/vnd.apple.mpegurl");
        return res.send(text);
      }

      const buffer = Buffer.from(await response.arrayBuffer());
      res.setHeader("Content-Type", contentType || "application/octet-stream");
      return res.send(buffer);
    }

    /* ───────────── EXTRACT MODE ───────────── */

    let videoId = req.query.video_id;

    if (!videoId && req.query.title) {
      videoId = await getVideoId(req.query.title);
    }

    if (!videoId) {
      return res.status(400).json({
        success: false,
        error: "Missing title or video_id",
      });
    }

    const m3u8 = await extractM3U8(videoId);

    if (!m3u8) {
      return res.status(404).json({
        success: false,
        error: "Stream not found",
      });
    }

    return res.json({
      success: true,
      video_id: videoId,
      m3u8,
      proxy_m3u8: `/api?proxy=1&url=${encodeURIComponent(m3u8)}`,
    });
  } catch (e) {
    return res.status(500).json({
      success: false,
      error: e.message,
    });
  }
}
