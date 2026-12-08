/** Exercise the production recorder with controlled media and upload failures. */
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import vm from 'node:vm';

const calls = [];
let failUpload = false;
let stops = 0;
class Recorder {
  static isTypeSupported() { return true; }
  constructor() { this.state = 'inactive'; this.mimeType = 'audio/webm'; this.listeners = []; }
  start() { this.state = 'recording'; }
  addEventListener(name, handler) { this.listeners.push(handler); }
  requestData() {
    queueMicrotask(() => {
      this.ondataavailable?.({ data: new Blob(['checkpoint']) });
      this.listeners.splice(0).forEach(listener => listener());
    });
  }
  stop() {
    this.state = 'inactive';
    queueMicrotask(() => {
      this.ondataavailable?.({ data: new Blob(['final voice']) });
      this.onstop?.();
    });
  }
}
const context = vm.createContext({
  Blob, FormData, MediaRecorder: Recorder, window: {},
  setTimeout, clearTimeout, setInterval, clearInterval, queueMicrotask,
});
const apiModule = new vm.SyntheticModule(['api'], function () {
  this.setExport('api', async (path, options) => {
    calls.push({ path, options });
    if (options.method === 'PUT' && failUpload) throw new Error('offline');
    return { id: 'recording' };
  });
}, { context });
const uiModule = new vm.SyntheticModule(['el', 'button', 'notify', 'run'], function () {
  for (const name of ['el', 'button', 'notify', 'run']) this.setExport(name, () => {});
}, { context });
const source = await fs.readFile('app/static/interview-audio.js', 'utf8');
assert.doesNotMatch(source, /SpeechRecognition|live-transcribe|transcrib/);
const module = new vm.SourceTextModule(source, { context });
await module.link(specifier => specifier.startsWith('./api.js') ? apiModule : uiModule);
await module.evaluate();
const { SessionAudio } = module.namespace;
const item = id => ({ id, recording_options: { bitrate: 64000, checkpoint_seconds: 3600 } });
const audio = new SessionAudio({ changed() {}, interrupted() {} });
async function begin(id) {
  const track = { stop() { stops += 1; } };
  audio.prepared = { getTracks: () => [track], getAudioTracks: () => [track] };
  await audio.begin(item(id));
}
try {
  await begin(11);
  assert.equal(audio.active, true);
  await audio.checkpoint();
  assert.equal(calls[1].options.body.get('final'), 'false');
  assert.equal(await calls[1].options.body.get('file').text(), 'checkpoint');
  // Re-rendering a running interview must not create a second recording.
  await audio.begin(item(11));
  assert.equal(calls.filter(call => call.options.method === 'POST').length, 1);
  await audio.finalize();
  assert.equal(audio.active, false);
  assert.equal(audio.pending, false);
  assert.equal(calls[2].options.body.get('final'), 'true');
  assert.equal(await calls[2].options.body.get('file').text(), 'checkpointfinal voice');
  const count = calls.length;
  await audio.finalize();
  assert.equal(calls.length, count);
  assert.ok(stops > 0);
  audio.clear();
  await begin(12);
  failUpload = true;
  await assert.rejects(audio.finalize(), /offline/);
  assert.equal(audio.pending, true);
  assert.equal((await audio.snapshot()).size, 'final voice'.length);
  await assert.rejects(audio.begin(item(13)), /上一段录音尚未保存/);
  assert.equal(audio.current.iid, 12);
  failUpload = false;
  await audio.finalize();
  assert.equal(audio.pending, false);
  assert.ok(calls.every(call => !/transcrib/.test(call.path)));
} finally { audio.clear(); }
