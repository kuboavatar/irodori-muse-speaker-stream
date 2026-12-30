// speaker-mouth: 恒久アドレス＋空インデックス＋チャンク追加。
//
// 最初に話者・モード・文ごとの恒久アドレスだけを渡す。
// 空インデックスには音声バイト列を含めない（0MB）。
// 選択した話者だけが生成され、MP3はバイトチャンクで
// 同じ恒久アドレスへ足されていく（グローイングファイル）。
//
// 音の住所:   /voice/<カードID>/<話者ID>/<モード>/<文番号>.cache?t=<聞く合言葉>
// 状態の住所: /voice/<カードID>/<話者ID>/<モード>/<文番号>.status.cache?t=<聞く合言葉>
// 合図の住所: /voice/<カードID>/signal.cache?t=<聞く合言葉>&s=<話者ID>&m=<モード>&n=<通し番号>
// 受け手の住所: /voice/receiver.cache?k=<受け手の合言葉>（WebSocket）
//   受け手が繋いでおき、合図が来た瞬間に押し返す。見回りはしない。
// 空インデックス登録: PUT /voice/<カードID>/index.cache（書き込み合言葉）
// チャンク追加: PUT 音の住所（書き込み合言葉、順番と最後かどうかを明示）
//
// KVへ置くのは認証記録だけ。音声・合図・状態はDurable Objectへ置く。
// KV list操作は廃止する。一覧取得の口は作らない。
// 聞く合言葉と書き込み合言葉は別々で、どちらもハッシュだけをKVへ置く。
// 書き込み合言葉はカードへ渡さない。

const SPEAKERS = new Set([0, 10, 350000, 350001, 900001]); // 900001=Museの声（任意）
const MODES = new Set(["full", "summary"]);
const MAX_CHUNK_BYTES = 64 * 1024;

function noStoreHeaders(extra = {}) {
  // カードから音の実物を取り出して保存できるよう、読み取り許可の印を付ける。
  // 住所には聞く合言葉が要るので、印だけでは読めない。
  return { "Cache-Control": "no-store", "Access-Control-Allow-Origin": "*",
    "Access-Control-Expose-Headers": "X-Mouth-State", ...extra };
}

function forbidden() {
  return new Response("forbidden", { status: 403, headers: noStoreHeaders() });
}

function badRequest() {
  return new Response("bad request", { status: 400, headers: noStoreHeaders() });
}

function notFound() {
  return new Response("not found", { status: 404, headers: noStoreHeaders() });
}

function methodNotAllowed() {
  return new Response("method not allowed", {
    status: 405,
    headers: noStoreHeaders(),
  });
}

function jsonResponse(value, status = 200) {
  return new Response(JSON.stringify(value), {
    status,
    headers: noStoreHeaders({ "Content-Type": "application/json" }),
  });
}

async function sha256Hex(text) {
  const digest = await crypto.subtle.digest(
    "SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)]
    .map((b) => b.toString(16).padStart(2, "0")).join("");
}

// kind は "listen"（聞く）か "write"（書き込み）。
// 記録が無い・期限切れ・不一致はすべて false（区別しない）。
async function authorized(env, cardId, token, kind) {
  if (!token) return false;
  const authRaw = await env.KV.get(`auth/${cardId}`, {
    type: "text",
    cacheTtl: 30,
  });
  if (!authRaw) return false;
  let auth;
  try {
    auth = JSON.parse(authRaw);
  } catch {
    return false;
  }
  const expected = kind === "write" ? auth.writeHash : auth.hash;
  if (!expected || !auth.exp ||
      Math.floor(Date.now() / 1000) > auth.exp) {
    return false;
  }
  return (await sha256Hex(token)) === expected;
}

function bearerToken(request) {
  const header = request.headers.get("Authorization") || "";
  return header.startsWith("Bearer ") ? header.slice(7) : "";
}

// 小さな無音MP3。audioタグの読み込みを成立させるためだけ。
function silentMp3() {
  const frameSize = 417;
  const frames = 10;
  const buf = new Uint8Array(frameSize * frames);
  for (let i = 0; i < frames; i++) {
    const o = i * frameSize;
    buf[o] = 0xff;
    buf[o + 1] = 0xfb;
    buf[o + 2] = 0x90;
    buf[o + 3] = 0x00;
  }
  return buf;
}

function silentResponse(extraHeaders = {}) {
  const body = silentMp3();
  return new Response(body, {
    status: 200,
    headers: noStoreHeaders({
      "Content-Type": "audio/mpeg",
      "Content-Length": String(body.byteLength),
      ...extraHeaders,
    }),
  });
}

function audioKey(speakerId, mode, num) {
  return `audio/${speakerId}/${mode}/${num}`;
}

// カードごとの空インデックス・音声チャンク・合図。
// 一覧取得は使わない。消すときは記録済みのチャンク数から辿る。
export class MouthDO {
  constructor(state) {
    this.state = state;
  }

  async alarm() {
    await this.state.storage.deleteAll();
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (url.pathname === "/index") return this.putIndex(request);
    if (url.pathname === "/chunk") return this.putChunk(request, url);
    if (url.pathname === "/audio") return this.getAudio(request, url);
    if (url.pathname === "/status") return this.getStatus(url);
    if (url.pathname === "/signal") return this.putSignal(url);
    if (url.pathname === "/connect") return this.connectReceiver(request);
    if (url.pathname === "/push") return this.pushSignal(request);
    if (url.pathname === "/request") {
      const req = await this.state.storage.get("req");
      if (!req) return jsonResponse({ request: null }, 404);
      return jsonResponse({ request: req });
    }
    return notFound();
  }

  async putIndex(request) {
    let body;
    try {
      body = await request.json();
    } catch {
      return badRequest();
    }
    const speakers = body && body.speakers;
    const counts = body && body.counts;
    const exp = body && body.exp;
    if (!Array.isArray(speakers) || !speakers.length ||
        speakers.some((s) => !SPEAKERS.has(s)) ||
        !counts || typeof counts !== "object" ||
        !Number.isInteger(exp) ||
        exp <= Math.floor(Date.now() / 1000)) {
      return badRequest();
    }
    for (const mode of MODES) {
      const n = counts[mode];
      if (!Number.isInteger(n) || n < 1 || n > 100) return badRequest();
    }
    const prev = await this.state.storage.get("index");
    if (prev) {
      // 同じ形の再登録だけ受ける。音が足された後に形を変えない。
      const same = JSON.stringify(prev.speakers) === JSON.stringify(speakers) &&
        prev.counts.full === counts.full &&
        prev.counts.summary === counts.summary;
      if (!same) return jsonResponse({ error: "index exists" }, 409);
      await this.state.storage.put("index", { speakers, counts, exp });
      await this.state.storage.setAlarm(exp * 1000);
      return jsonResponse({ ok: true, state: "empty" });
    }
    await this.state.storage.put("index", { speakers, counts, exp });
    await this.state.storage.setAlarm(exp * 1000);
    return jsonResponse({ ok: true, state: "empty" });
  }

  async validAddress(url) {
    const speakerId = Number(url.searchParams.get("s"));
    const mode = url.searchParams.get("m");
    const num = Number(url.searchParams.get("num"));
    if (!SPEAKERS.has(speakerId) || !MODES.has(mode) ||
        !Number.isInteger(num) || num < 1) {
      return null;
    }
    const index = await this.state.storage.get("index");
    if (!index || !index.speakers.includes(speakerId) ||
        num > index.counts[mode]) {
      return null;
    }
    return { speakerId, mode, num, index };
  }

  async putChunk(request, url) {
    const addr = await this.validAddress(url);
    if (!addr) return notFound();
    const chunkIndex = Number(request.headers.get("X-Mouth-Chunk"));
    const isFinal = request.headers.get("X-Mouth-Final") === "1";
    const isReset = request.headers.get("X-Mouth-Reset") === "1";
    if (!Number.isInteger(chunkIndex) || chunkIndex < 0 || chunkIndex > 10000) {
      return badRequest();
    }
    if (isReset && chunkIndex !== 0) return badRequest();
    const body = await request.arrayBuffer();
    if (!body.byteLength || body.byteLength > MAX_CHUNK_BYTES) {
      return badRequest();
    }

    const base = audioKey(addr.speakerId, addr.mode, addr.num);
    let meta = await this.state.storage.get(`${base}/meta`);
    if (isReset && meta) {
      for (let i = 0; i < meta.chunks; i++) {
        await this.state.storage.delete(`${base}/chunk/${i}`);
      }
      meta = null;
    }
    const chunks = meta ? meta.chunks : 0;
    if (chunkIndex < chunks) {
      // 再送は、同じバイト列なら成功、違えば競合。
      const prev = await this.state.storage.get(`${base}/chunk/${chunkIndex}`);
      const same = prev && prev.byteLength === body.byteLength &&
        new Uint8Array(prev).every((b, i) => b === new Uint8Array(body)[i]);
      if (!same) return jsonResponse({ error: "chunk conflict" }, 409);
      return jsonResponse({
        ok: true,
        state: meta.state,
        bytes: meta.bytes,
        chunks: meta.chunks,
      });
    }
    if (chunkIndex !== chunks) {
      return jsonResponse({ error: "chunk out of order", chunks }, 409);
    }
    await this.state.storage.put(`${base}/chunk/${chunkIndex}`, body);
    const next = {
      state: isFinal ? "complete" : "growing",
      bytes: (meta ? meta.bytes : 0) + body.byteLength,
      chunks: chunks + 1,
      updatedAt: Math.floor(Date.now() / 1000),
    };
    await this.state.storage.put(`${base}/meta`, next);
    return jsonResponse({ ok: true, ...next });
  }

  async getStatus(url) {
    const addr = await this.validAddress(url);
    if (!addr) return notFound();
    const meta = await this.state.storage.get(
      `${audioKey(addr.speakerId, addr.mode, addr.num)}/meta`);
    const state = meta ? meta.state : "empty";
    const headers = {
      "X-Mouth-State": state,
      "X-Mouth-Bytes": String(meta ? meta.bytes : 0),
      "X-Mouth-Chunks": String(meta ? meta.chunks : 0),
    };
    if (state !== "complete") {
      return new Response("not ready", {
        status: 404,
        headers: noStoreHeaders(headers),
      });
    }
    return silentResponse(headers);
  }

  async getAudio(request, url) {
    const addr = await this.validAddress(url);
    if (!addr) return notFound();
    const base = audioKey(addr.speakerId, addr.mode, addr.num);
    const meta = await this.state.storage.get(`${base}/meta`);
    if (!meta || !meta.bytes) {
      return new Response("not found", {
        status: 404,
        headers: noStoreHeaders({ "X-Mouth-State": "empty" }),
      });
    }
    const buf = new Uint8Array(meta.bytes);
    let offset = 0;
    for (let i = 0; i < meta.chunks; i++) {
      const chunk = await this.state.storage.get(`${base}/chunk/${i}`);
      if (!chunk) return notFound();
      buf.set(new Uint8Array(chunk), offset);
      offset += chunk.byteLength;
    }
    const total = buf.byteLength;
    const headers = noStoreHeaders({
      "Content-Type": "audio/mpeg",
      "Accept-Ranges": "bytes",
      "X-Mouth-State": meta.state,
      "X-Mouth-Bytes": String(total),
      "X-Mouth-Chunks": String(meta.chunks),
    });
    const range = request.headers.get("Range");
    const rm = range && range.match(/^bytes=(\d*)-(\d*)$/);
    if (rm && (rm[1] !== "" || rm[2] !== "")) {
      let start, end;
      if (rm[1] === "") {
        const suffix = parseInt(rm[2], 10);
        start = Math.max(0, total - suffix);
        end = total - 1;
      } else {
        start = parseInt(rm[1], 10);
        end = rm[2] === "" ? total - 1
                           : Math.min(parseInt(rm[2], 10), total - 1);
      }
      if (start > end || start >= total) {
        return new Response(null, {
          status: 416,
          headers: { ...headers, "Content-Range": `bytes */${total}` },
        });
      }
      const slice = buf.slice(start, end + 1);
      return new Response(request.method === "HEAD" ? null : slice, {
        status: 206,
        headers: {
          ...headers,
          "Content-Range": `bytes ${start}-${end}/${total}`,
          "Content-Length": String(end - start + 1),
        },
      });
    }
    return new Response(request.method === "HEAD" ? null : buf, {
      status: 200,
      headers: { ...headers, "Content-Length": String(total) },
    });
  }

  async putSignal(url) {
    const seqText = url.searchParams.get("n");
    if (seqText === null || !/^\d{1,15}$/.test(seqText)) return badRequest();
    const seq = parseInt(seqText, 10);
    const speakerId = Number(url.searchParams.get("s"));
    const mode = url.searchParams.get("m");
    if (!SPEAKERS.has(speakerId) || !MODES.has(mode)) return badRequest();
    const prev = await this.state.storage.get("req");
    if (!prev || prev.seq !== seq) {
      await this.state.storage.put("req", {
        speakerId,
        mode,
        seq,
        at: Math.floor(Date.now() / 1000),
      });
    }
    return silentResponse();
  }

  // 受け手（生成する側）がWebSocketで繋いでおく口。
  // 繋がっていない間の合図は pending に残し、繋いだ時に押し返す。
  async connectReceiver(request) {
    if (request.headers.get("Upgrade") !== "websocket") {
      return new Response("expected websocket", { status: 426 });
    }
    const pair = new WebSocketPair();
    this.state.acceptWebSocket(pair[1]);
    const pending = (await this.state.storage.get("pending")) || [];
    for (const item of pending) {
      try { pair[1].send(JSON.stringify(item)); } catch (e) { /* 次回 */ }
    }
    return new Response(null, { status: 101, webSocket: pair[0] });
  }

  async pushSignal(request) {
    let item;
    try {
      item = await request.json();
    } catch (e) {
      return badRequest();
    }
    if (!item || typeof item.cardId !== "string" ||
        !SPEAKERS.has(item.speakerId) || !MODES.has(item.mode) ||
        typeof item.seq !== "number") {
      return badRequest();
    }
    const pending = (await this.state.storage.get("pending")) || [];
    const key = `${item.cardId}:${item.seq}`;
    if (!pending.some((p) => `${p.cardId}:${p.seq}` === key)) {
      pending.push(item);
      while (pending.length > 50) pending.shift();
      await this.state.storage.put("pending", pending);
    }
    const text = JSON.stringify(item);
    for (const ws of this.state.getWebSockets()) {
      try { ws.send(text); } catch (e) { /* 切断済みは次回 */ }
    }
    return jsonResponse({ pushed: true, receivers: this.state.getWebSockets().length });
  }

  async webSocketMessage(ws, message) {
    let data;
    try {
      data = JSON.parse(message);
    } catch (e) {
      return;
    }
    if (data && data.ping) {
      try { ws.send(JSON.stringify({ pong: true })); } catch (e) { /* ignore */ }
      return;
    }
    if (data && data.ack) {
      const pending = (await this.state.storage.get("pending")) || [];
      const next = pending.filter(
        (p) => !(p.cardId === data.ack.cardId && p.seq === data.ack.seq));
      if (next.length !== pending.length) {
        await this.state.storage.put("pending", next);
      }
    }
  }

  async webSocketClose(ws, code, reason, wasClean) {
    try { ws.close(code, reason); } catch (e) { /* ignore */ }
  }

  async webSocketError(ws, error) {
    try { ws.close(1011, "error"); } catch (e) { /* ignore */ }
  }
}

function stubFor(env, cardId) {
  return env.MOUTH_DO.get(env.MOUTH_DO.idFromName(cardId));
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (!env.MOUTH_DO) {
      return new Response("not ready", {
        status: 503,
        headers: noStoreHeaders(),
      });
    }

    if (url.pathname === "/voice/receiver.cache") {
      const key = url.searchParams.get("k") || "";
      if (!env.RECEIVER_SECRET || key !== env.RECEIVER_SECRET) {
        return forbidden();
      }
      return stubFor(env, "__receiver__").fetch(
        "https://mouth-do/connect", { headers: request.headers });
    }

    const indexMatch = url.pathname.match(
      /^\/voice\/([A-Za-z0-9_-]{1,64})\/index\.cache$/);
    if (indexMatch) {
      if (request.method !== "PUT") return methodNotAllowed();
      const cardId = indexMatch[1];
      if (!(await authorized(env, cardId, bearerToken(request), "write"))) {
        return forbidden();
      }
      return stubFor(env, cardId).fetch("https://mouth-do/index", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: await request.text(),
      });
    }

    const signalMatch = url.pathname.match(
      /^\/voice\/([A-Za-z0-9_-]{1,64})\/signal\.cache$/);
    if (signalMatch) {
      if (request.method !== "GET") return methodNotAllowed();
      const cardId = signalMatch[1];
      const token = url.searchParams.get("t") || "";
      if (!(await authorized(env, cardId, token, "listen"))) {
        return forbidden();
      }
      const s = url.searchParams.get("s");
      const m = url.searchParams.get("m");
      const n = url.searchParams.get("n");
      if (s === null || !/^\d{1,10}$/.test(s) || !SPEAKERS.has(Number(s)) ||
          !MODES.has(m) || n === null || !/^\d{1,15}$/.test(n)) {
        return badRequest();
      }
      const recorded = await stubFor(env, cardId).fetch(
        `https://mouth-do/signal?s=${encodeURIComponent(s)}` +
        `&m=${encodeURIComponent(m)}&n=${encodeURIComponent(n)}`);
      // 合図に生成開始のトリガーを埋める。受け手へその場で押し返す。
      ctx.waitUntil(stubFor(env, "__receiver__").fetch(
        "https://mouth-do/push", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            cardId,
            speakerId: Number(s),
            mode: m,
            seq: Number(n),
          }),
        }).catch(() => {}));
      return recorded;
    }

    const requestMatch = url.pathname.match(
      /^\/voice\/([A-Za-z0-9_-]{1,64})\/request\.cache$/);
    if (requestMatch) {
      if (request.method !== "GET") return methodNotAllowed();
      const cardId = requestMatch[1];
      const token = url.searchParams.get("t") || "";
      if (!(await authorized(env, cardId, token, "listen"))) {
        return forbidden();
      }
      return stubFor(env, cardId).fetch("https://mouth-do/request");
    }

    const audioMatch = url.pathname.match(
      /^\/voice\/([A-Za-z0-9_-]{1,64})\/(\d{1,10})\/(full|summary)\/([1-9][0-9]{0,5})\.(cache|status\.cache)$/);
    if (audioMatch) {
      const [, cardId, speakerId, mode, num, kind] = audioMatch;
      if (!SPEAKERS.has(Number(speakerId))) return notFound();
      const internal = `https://mouth-do/${kind === "cache" ? "audio" : "status"}` +
        `?s=${speakerId}&m=${mode}&num=${num}`;
      if (request.method === "PUT" && kind === "cache") {
        if (!(await authorized(env, cardId, bearerToken(request), "write"))) {
          return forbidden();
        }
        return stubFor(env, cardId).fetch(
          internal.replace("/audio", "/chunk"), {
            method: "PUT",
            headers: {
              "X-Mouth-Chunk": request.headers.get("X-Mouth-Chunk") || "",
              "X-Mouth-Final": request.headers.get("X-Mouth-Final") || "0",
              "X-Mouth-Reset": request.headers.get("X-Mouth-Reset") || "0",
            },
            body: await request.arrayBuffer(),
          });
      }
      if (request.method !== "GET" && request.method !== "HEAD") {
        return methodNotAllowed();
      }
      const token = url.searchParams.get("t") || "";
      if (!(await authorized(env, cardId, token, "listen"))) {
        return forbidden();
      }
      return stubFor(env, cardId).fetch(internal, {
        method: request.method,
        headers: { Range: request.headers.get("Range") || "" },
      });
    }

    return notFound();
  },
};
