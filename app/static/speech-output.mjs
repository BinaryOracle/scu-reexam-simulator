/** Local system voice preferences shared by interview prompts and admin auditions. */
export const SPEECH_PRESETS = {
  zh_female_clear: { label: "清晰女声", candidates: ["Tingting", "婷婷", "Huihui", "慧慧"] },
  zh_female_warm: { label: "温和女声", candidates: ["Meijia", "美嘉", "美佳", "Yaoyao", "瑶瑶", "Yating", "雅婷"] },
  zh_male_calm: { label: "沉稳男声", candidates: ["Kangkang", "康康", "Li-mu", "李沐"] },
  zh_male_clear: { label: "清朗男声", candidates: ["Yu-shu", "语舒", "宇书", "Yunyang", "云扬"] },
};
let generation = 0;
let activeUtterance = null;

/** Cancel playback and invalidate any pending voice discovery. */
export function cancelSpeech() {
  generation += 1;
  window.speechSynthesis?.cancel();
  activeUtterance = null;
}

async function installedVoices(synth) {
  if (synth.getVoices().length) return synth.getVoices();
  return new Promise(resolve => {
    const done = () => {
      clearTimeout(timer);
      synth.removeEventListener("voiceschanged", changed);
      resolve(synth.getVoices());
    };
    const changed = () => { if (synth.getVoices().length) done(); };
    const timer = setTimeout(done, 1500);
    synth.addEventListener("voiceschanged", changed);
    changed();
  });
}

function resolveVoice(voices, preset) {
  const preference = SPEECH_PRESETS[preset] || SPEECH_PRESETS.zh_female_clear;
  const preferred = preference.candidates.map(name => voices.find(voice => voice.name.toLowerCase().includes(name.toLowerCase()))).find(Boolean);
  return { voice: preferred || voices.find(voice => /^zh[-_]CN$/i.test(voice.lang)) || voices[0], fallback: !preferred };
}

/** Report local preset availability using the same selection as actual playback. */
export async function speechAvailability() {
  const synth = window.speechSynthesis;
  const voices = synth ? (await installedVoices(synth)).filter(voice => voice.localService && /^zh(?:-|_)/i.test(voice.lang)) : [];
  return Object.entries(SPEECH_PRESETS).map(([preset, { label }]) => {
    const { voice, fallback } = resolveVoice(voices, preset);
    return { preset, label, voiceName: voice?.name || null, fallback };
  });
}

/** Speak only with installed Chinese voices; report the actual voice and fallback. */
export async function speak(text, preset = "zh_female_clear", { isCurrent = () => true, onError = () => {} } = {}) {
  const synth = window.speechSynthesis;
  if (!synth || !window.SpeechSynthesisUtterance)
    throw new Error("当前浏览器不支持系统语音，请使用新版 Chrome、Edge 或 Safari");
  cancelSpeech();
  const task = generation;
  const voices = (await installedVoices(synth)).filter(voice => voice.localService && /^zh(?:-|_)/i.test(voice.lang));
  if (task !== generation || !isCurrent()) return null;
  if (!voices.length)
    throw new Error("未检测到本地中文语音，请在系统语音设置中安装普通话音色后重新打开浏览器");
  const { voice, fallback } = resolveVoice(voices, preset);
  const utterance = new window.SpeechSynthesisUtterance(text);
  utterance.voice = voice;
  utterance.lang = voice.lang;
  utterance.rate = 0.96;
  utterance.pitch = 1;
  utterance.onend = () => { if (activeUtterance === utterance) activeUtterance = null; };
  utterance.onerror = event => {
    if (task === generation && isCurrent() && !["canceled", "interrupted"].includes(event.error))
      onError(new Error("系统语音播放失败，请检查设备音量或重新打开浏览器"));
    if (activeUtterance === utterance) activeUtterance = null;
  };
  activeUtterance = utterance;
  synth.speak(utterance);
  return { voiceName: voice.name, fallback };
}
