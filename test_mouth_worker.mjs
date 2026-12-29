// Workerのローカル試験。恒久アドレス＋空インデックス＋チャンク追加。
// KV list操作は使わない。実行: node test_mouth_worker.mjs
import worker, { MouthDO } from "./worker.js";
import { createHash } from "node:crypto";

const listen = "listen-token";
const write = "write-token";
const hash = (s) => createHash("sha256").update(s).digest("hex");
const exp = Math.floor(Date.now() / 1000) + 3600;

const storage = new Map();
const doState = {
  storage: {
    async get(k) { return storage.get(k); },
    async put(k, v) { storage.set(k, v); },
    async delete(k) { storage.delete(k); },
    async deleteAll() { storage.clear(); },
    async setAlarm() {},
  },
};
const mouth = new MouthDO(doState);
const env = {
  KV: {
    async get(key) {
      if (key !== "auth/ms-test") return null;
      return JSON.stringify({ hash: hash(listen), writeHash: hash(write), exp });
    },
  },
  MOUTH_DO: {
    idFromName: (name) => name,
    get: () => ({ fetch: (url, init) => mouth.fetch(new Request(url, init)) }),
  },
};

let passed = 0;
function check(name, cond) {
  if (!cond) throw new Error(`FAIL: ${name}`);
  passed++;
  console.log(`ok ${passed}: ${name}`);
}
const call = (path, init) =>
  worker.fetch(new Request(`https://kuboavatar.com${path}`, init), env);
const audioPath = (speaker, mode, num) =>
  `/voice/ms-test/${speaker}/${mode}/${num}.cache?t=${listen}`;
const statusPath = (speaker, mode, num) =>
  `/voice/ms-test/${speaker}/${mode}/${num}.status.cache?t=${listen}`;

// 空インデックス登録（音声なし）
let r = await call("/voice/ms-test/index.cache", {
  method: "PUT",
  headers: { Authorization: `Bearer ${write}` },
  body: JSON.stringify({
    speakers: [0, 10, 350000, 350001],
    counts: { full: 2, summary: 1 },
    exp,
  }),
});
check("空インデックス登録200", r.status === 200);

r = await call(audioPath(10, "full", 1));
check("空の恒久アドレスは404", r.status === 404);
check("空の状態ヘッダー", r.headers.get("X-Mouth-State") === "empty");
r = await call(statusPath(10, "full", 1));
check("空の状態口は404", r.status === 404);
r = await call(audioPath(0, "full", 1));
check("未選択の話者も空404", r.status === 404);

// 書き込み合言葉なしは403
r = await call("/voice/ms-test/10/full/1.cache", {
  method: "PUT",
  headers: { "X-Mouth-Chunk": "0", "X-Mouth-Final": "0" },
  body: new Uint8Array([1, 2, 3]),
});
check("書き込み合言葉なし403", r.status === 403);

// 順番が飛んだチャンクは409
r = await call("/voice/ms-test/10/full/1.cache", {
  method: "PUT",
  headers: {
    Authorization: `Bearer ${write}`,
    "X-Mouth-Chunk": "1",
    "X-Mouth-Final": "0",
  },
  body: new Uint8Array([4, 5]),
});
check("順番飛び409", r.status === 409);

// チャンクを足していく（グローイング）
r = await call("/voice/ms-test/10/full/1.cache", {
  method: "PUT",
  headers: {
    Authorization: `Bearer ${write}`,
    "X-Mouth-Chunk": "0",
    "X-Mouth-Final": "0",
    "X-Mouth-Reset": "1",
  },
  body: new Uint8Array([1, 2, 3]),
});
let body = await r.json();
check("1チャンク目 growing", r.status === 200 && body.state === "growing" && body.bytes === 3);
r = await call(statusPath(10, "full", 1));
check("成長中の状態口は404", r.status === 404);
check("成長中の状態ヘッダー", r.headers.get("X-Mouth-State") === "growing");
r = await call(audioPath(10, "full", 1));
check("成長中は足された分まで200", r.status === 200 &&
  Buffer.from(await r.arrayBuffer()).equals(Buffer.from([1, 2, 3])));

r = await call("/voice/ms-test/10/full/1.cache", {
  method: "PUT",
  headers: {
    Authorization: `Bearer ${write}`,
    "X-Mouth-Chunk": "1",
    "X-Mouth-Final": "1",
  },
  body: new Uint8Array([4, 5]),
});
body = await r.json();
check("最後のチャンクで complete", r.status === 200 && body.state === "complete" && body.bytes === 5);
r = await call(statusPath(10, "full", 1));
check("完了の状態口は200", r.status === 200);
r = await call(audioPath(10, "full", 1));
check("完了した音は全部取れる", r.status === 200 &&
  Buffer.from(await r.arrayBuffer()).equals(Buffer.from([1, 2, 3, 4, 5])));
r = await call(audioPath(10, "full", 1), { headers: { Range: "bytes=1-3" } });
check("Range 206", r.status === 206 &&
  Buffer.from(await r.arrayBuffer()).equals(Buffer.from([2, 3, 4])));
r = await call("/voice/ms-test/10/full/1.cache?t=wrong");
check("聞く合言葉違い403", r.status === 403);
r = await call(audioPath(0, "full", 1));
check("未選択の話者は空のまま", r.status === 404);

// 合図（再生を押した時点）と取得
r = await call(`/voice/ms-test/signal.cache?t=${listen}&s=0&m=full&n=42`);
check("合図200", r.status === 200);
r = await call(`/voice/ms-test/request.cache?t=${listen}`);
body = await r.json();
check("合図が話者ごとに記録される",
  body.request.speakerId === 0 && body.request.mode === "full" && body.request.seq === 42);
r = await call(`/voice/ms-test/signal.cache?t=wrong&s=0&m=full&n=43`);
check("合図の合言葉違い403", r.status === 403);

// 一覧取得の口は無い
r = await call("/voice/_backend/requests");
check("合図一覧の口は404（廃止）", r.status === 404);

console.log(`all ${passed} checks passed`);
