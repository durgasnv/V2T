// SDK session tests: the real sdk/local-dictation.js with a fake browser (no models, no Chrome).
// Run:  npm run test:sdk
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const SRC = readFileSync(new URL("../sdk/local-dictation.js", import.meta.url), "utf8");
const tick = () => new Promise((r) => setTimeout(r, 5));

function load({ mic, chrome, config = {} } = {}) {
  const listeners = {}, sent = [], events = [], sockets = [], mics = [];
  const newStream = () => { const s = { stopped: false, getTracks: () => [{ stop() { s.stopped = true; } }] }; mics.push(s); return s; };
  class TextArea {
    value = ""; selectionStart = 0; selectionEnd = 0; dataset = {};
    getAttribute() { return ""; } focus() {} setSelectionRange() {}
  }
  class Input {}
  class WS {
    static OPEN = 1;
    readyState = 0;
    constructor() { sockets.push(this); }
    send(x) { sent.push(typeof x === "string" ? JSON.parse(x) : "audio"); }
    close(code) { if (this.readyState === 3) return; this.readyState = 3; setTimeout(() => this.onclose?.({ code: code ?? 1000 })); }
    open() { this.readyState = 1; this.onopen(); }
    reply(msg) { this.onmessage({ data: JSON.stringify(msg) }); }
  }
  let node;
  class AC { audioWorklet = { addModule: async () => {} }; createMediaStreamSource() { return { connect() {} }; } async close() {} }
  class ANode { port = {}; constructor() { node = this; } disconnect() {} }
  const el = new TextArea();
  const typed = [];
  const window = { dispatchEvent: (e) => events.push(e.detail), LocalDictationConfig: { showPill: false, ...config } };
  const env = {
    window, chrome, WebSocket: WS, AudioContext: AC, AudioWorkletNode: ANode,
    HTMLTextAreaElement: TextArea, HTMLInputElement: Input,
    document: { documentElement: { hasAttribute: () => false, setAttribute() {} }, activeElement: el, title: "",
                execCommand: (_c, _u, t) => { typed.push(t); return true; } },
    navigator: { mediaDevices: { getUserMedia: () => (mic ? mic(newStream) : Promise.resolve(newStream())) } },
    CustomEvent: class { constructor(_t, o) { this.detail = o.detail; } },
    addEventListener: (k, f) => { listeners[k] = f; },
    location: { hostname: "x" }, URL: { createObjectURL: () => "" }, Blob: class {},
    InputEvent: class {}, getSelection: () => null,
  };
  new Function(...Object.keys(env), SRC)(...Object.values(env));
  return { LD: window.LocalDictation, listeners, sent, sockets, mics, el, typed,
           types: () => sent.map((m) => m.type ?? m), stages: () => events.map((e) => e.stage),
           lastError: () => events.findLast((e) => e.stage === "error")?.message,
           frame: () => node.port.onmessage({ data: new ArrayBuffer(4) }) };
}
async function recording(opts) {
  const x = load(opts);
  x.LD.start(); await tick(); x.sockets[0].open(); await tick();
  return x;
}
async function assertCanRestart(x) {
  const n = x.sockets.length;
  x.LD.start(); await tick();
  assert.equal(x.sockets.length, n + 1, "a new dictation can start");
}

test("normal dictation: init, context, audio, one commit, text typed", async () => {
  const x = await recording();
  x.frame(); x.LD.stop(); await tick();
  assert.deepEqual(x.types(), ["init", "context", "audio", "commit"]);
  x.sockets[0].reply({ type: "result", text: "hi" }); await tick();
  assert.deepEqual(x.typed, ["hi"]);
  assert.deepEqual(x.stages(), ["listening", "processing", "result", "idle"]);
  await assertCanRestart(x);
});

test("audio captured and released before the socket opens is still sent after init", async () => {
  const x = load();
  x.LD.start(); await tick(); x.frame(); x.LD.stop(); x.sockets[0].open(); await tick();
  assert.deepEqual(x.types(), ["init", "context", "audio", "commit"]);
});

test("server dropping while speaking reports an error and frees the session", async () => {
  const x = await recording();
  x.sockets[0].close(1006); await tick();
  assert.equal(x.lastError(), "Connection closed before result");
  assert.ok(x.mics[0].stopped);
  await assertCanRestart(x);
});

test("a rejected secret says so", async () => {
  const x = await recording();
  x.sockets[0].close(4403); await tick();
  assert.match(x.lastError(), /secret/i);
});

test("an unreachable server says so", async () => {
  const x = load();
  x.LD.start(); await tick(); x.sockets[0].onerror(); x.sockets[0].close(1006); await tick();
  assert.match(x.lastError(), /not reachable/);
  assert.equal(x.stages().filter((s) => s === "error").length, 1);
  await assertCanRestart(x);
});

test("text insertion that throws frees the session", async () => {
  const x = await recording();
  x.LD.stop(); x.el.focus = () => { throw new Error("boom"); };
  try { x.sockets[0].reply({ type: "result", text: "hi" }); } catch { /* old code threw */ }
  await tick();
  assert.match(x.lastError() ?? "", /boom/);
  await assertCanRestart(x);
});

test("email fields (no cursor position allowed) still get the text", async () => {
  const x = load();
  x.el.selectionStart = x.el.selectionEnd = null;
  x.el.setSelectionRange = () => { throw new Error("InvalidStateError"); };
  x.LD.start(); await tick(); x.sockets[0].open(); await tick(); x.LD.stop();
  x.sockets[0].reply({ type: "result", text: "hi" });
  assert.deepEqual(x.typed, ["hi"]);
});

test("release before the mic is ready sends nothing and stops the mic when it arrives", async () => {
  let give;
  const x = load({ mic: (s) => new Promise((r) => { give = () => r(s()); }) });
  x.LD.start(); await tick(); x.sockets[0].open(); x.LD.stop(); await tick();
  give(); await tick();
  assert.deepEqual(x.types(), []);
  assert.ok(x.mics[0].stopped);
  await assertCanRestart(x);
});

test("a late mic error from an old session leaves the new one alone", async () => {
  let reject, calls = 0;
  const x = load({ mic: (s) => (calls++ ? Promise.resolve(s()) : new Promise((_, r) => { reject = r; })) });
  x.LD.start(); await tick(); x.LD.stop(true); x.LD.start(); await tick(); x.sockets[1].open(); await tick();
  reject(new Error("old")); await tick();
  assert.ok(x.LD.isActive());
  assert.ok(!x.stages().includes("error"));
});

test("Esc cancels: nothing typed, session freed", async () => {
  const x = await recording();
  x.LD.stop(true); await tick();
  assert.deepEqual(x.types(), ["init", "context", "cancel"]);
  assert.deepEqual(x.stages(), ["listening", "idle"]);
  await assertCanRestart(x);
});

const hotkey = { code: "Space", ctrlKey: true, shiftKey: true, preventDefault() {}, stopPropagation() {} };
test("losing window focus while holding the keys stops recording", async () => {
  const x = load();
  x.listeners.keydown(hotkey); await tick(); x.sockets[0].open(); await tick();
  x.listeners.blur?.({}); await tick();
  assert.ok(!x.LD.isActive());
  assert.equal(x.types().at(-1), "commit");
});

test("losing focus does not stop a recording started with the mic button", async () => {
  const x = await recording();
  x.listeners.blur?.({});
  assert.ok(x.LD.isActive());
});

test("the extension sends the secret saved on its options page", async () => {
  const chrome = { runtime: { id: "ext", getURL: (p) => p }, storage: { local: { get: async () => ({ secret: "s3cret" }) } } };
  const x = await recording({ chrome });
  assert.equal(x.sent[0].secret, "s3cret");
});

test("a page sends the secret from its config", async () => {
  const x = await recording({ config: { secret: "page" } });
  assert.equal(x.sent[0].secret, "page");
});

test("extension ships an options page and the storage permission", () => {
  const read = (f) => readFileSync(new URL("../extension/" + f, import.meta.url), "utf8");
  const m = JSON.parse(read("manifest.json"));
  assert.ok(m.permissions?.includes("storage"));
  assert.match(read(m.options_ui.page), /options\.js/);
});

test("extension copy matches the SDK", () => {
  assert.equal(readFileSync(new URL("../extension/local-dictation.js", import.meta.url), "utf8"), SRC);
});
