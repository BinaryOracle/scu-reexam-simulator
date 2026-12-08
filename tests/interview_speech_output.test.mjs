import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../app/static/interview.js", import.meta.url), "utf8");
const settings = await readFile(new URL("../app/static/index.html", import.meta.url), "utf8");

test("interview speech uses a browser voice preset without speech service requests", () => {
  assert.match(source, /cancelSpeech/);
  assert.match(source, /speech-settings/);
  assert.match(source, /await speak/);
  assert.doesNotMatch(source, /stage-speech|expert-speech/);
});

test("interview UI has no transcription or feedback controls", () => {
  assert.doesNotMatch(source, /live-transcribe|语音转写|生成整场面试点评|feedback-panel/);
  assert.doesNotMatch(settings, /语音识别（ASR）|语音合成（TTS）|整场点评|生成整场面试点评/);
});

const { speak, cancelSpeech } = await import('../app/static/speech-output.mjs');
function browser(voices = []) {
  const listeners = new Set();
  const spoken = [];
  const synth = {
    getVoices: () => voices,
    cancel() {}, speak: utterance => spoken.push(utterance),
    addEventListener: (name, handler) => listeners.add(handler),
    removeEventListener: (name, handler) => listeners.delete(handler),
  };
  globalThis.window = { speechSynthesis: synth, SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } } };
  return { spoken, load(items) { voices = items; listeners.forEach(handler => handler()); } };
}
const tingting = { name: 'Tingting', lang: 'zh-CN', localService: true };

test('speech selects installed preset and reports fallback accurately', async () => {
  const b = browser([tingting, { name: 'remote', lang: 'zh-CN', localService: false }]);
  assert.deepEqual(await speak('提示'), { voiceName: 'Tingting', fallback: false });
  assert.equal(b.spoken[0].voice, tingting);
  assert.deepEqual(await speak('提示', 'zh_male_calm'), { voiceName: 'Tingting', fallback: true });
});

test('cloud-only voices are never used', async () => {
  const b = browser([{ name: 'online', lang: 'zh-CN', localService: false }]);
  await assert.rejects(speak('提示'), /安装普通话音色/);
  assert.equal(b.spoken.length, 0);
});

test('delayed voices load and leaving a stage cancels pending playback', async () => {
  const b = browser();
  const pending = speak('旧环节');
  cancelSpeech();
  b.load([tingting]);
  assert.equal(await pending, null);
  assert.equal(b.spoken.length, 0);
  const c = browser();
  const next = speak('新环节');
  c.load([tingting]);
  assert.equal((await next).voiceName, 'Tingting');
  assert.equal(c.spoken[0].text, '新环节');
});

test('speech errors are actionable while intentional cancellation stays quiet', async () => {
  const b = browser([tingting]);
  const errors = [];
  await speak('提示', 'zh_female_clear', { onError: error => errors.push(error.message) });
  b.spoken[0].onerror({ error: 'interrupted' });
  assert.equal(errors.length, 0);
  b.spoken[0].onerror({ error: 'audio-busy' });
  assert.match(errors[0], /重新打开浏览器/);
  cancelSpeech();
  b.spoken[0].onerror({ error: 'audio-busy' });
  assert.equal(errors.length, 1);
});

test('voice availability distinguishes installed presets from actual fallback voices', async () => {
  const speech = await import('../app/static/speech-output.mjs');
  browser([tingting, { name: '云端美佳', lang: 'zh-CN', localService: false }]);
  assert.equal(typeof speech.speechAvailability, 'function');
  const choices = await speech.speechAvailability();
  assert.deepEqual(choices.map(({preset, voiceName, fallback}) => ({preset, voiceName, fallback})), [
    {preset:'zh_female_clear',voiceName:'Tingting',fallback:false},
    {preset:'zh_female_warm',voiceName:'Tingting',fallback:true},
    {preset:'zh_male_calm',voiceName:'Tingting',fallback:true},
    {preset:'zh_male_clear',voiceName:'Tingting',fallback:true},
  ]);
  const b = browser();
  const pending = speech.speechAvailability();
  b.load([tingting, {name:'Yu-shu',lang:'zh-CN',localService:true}]);
  assert.equal((await pending).find(choice => choice.preset === 'zh_male_clear').fallback, false);
});

test('macOS localized Meijia and Yu-shu voices match their intended presets', async () => {
  const meijia = {name:'美嘉',lang:'zh-TW',localService:true};
  const yushu = {name:'语舒',lang:'zh-CN',localService:true};
  const b = browser([tingting, meijia, yushu]);
  assert.deepEqual(await speak('试听', 'zh_female_warm'), {voiceName:'美嘉',fallback:false});
  assert.equal(b.spoken[0].voice, meijia);
  assert.deepEqual(await speak('试听', 'zh_male_clear'), {voiceName:'语舒',fallback:false});
  assert.equal(b.spoken[1].voice, yushu);
});
