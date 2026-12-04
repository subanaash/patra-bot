// Nepali voice helpers: record the microphone as 16 kHz WAV (works in every modern browser, Nepali included)
// and play server-generated speech. The server side lives in backend/app/api/speech.py.
import { useEffect, useState } from "react";
import { api } from "./api";

export const canRecord =
  typeof navigator !== "undefined" &&
  !!navigator.mediaDevices?.getUserMedia &&
  typeof MediaRecorder !== "undefined";

// ---- is server voice switched on? (asked once, shared by every component) ------------------------
let statusPromise = null;
export const loadVoiceStatus = () => {
  if (!statusPromise) {
    statusPromise = api.speech.status().then((r) => !!r.enabled).catch(() => {
      statusPromise = null; // try again next time (e.g. before login)
      return false;
    });
  }
  return statusPromise;
};

// null = still checking, true / false = known
export function useServerVoice() {
  const [on, setOn] = useState(null);
  useEffect(() => {
    let alive = true;
    loadVoiceStatus().then((v) => alive && setOn(v));
    return () => { alive = false; };
  }, []);
  return on;
}

// ---- recording -------------------------------------------------------------------------------------
function encodeWav(samples, rate) {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const str = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true);
  str(8, "WAVE"); str(12, "fmt "); v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); v.setUint16(22, 1, true);            // PCM, mono
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true);
  v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  str(36, "data"); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buf], { type: "audio/wav" });
}

// any recording the browser made -> mono 16 kHz WAV (null if it is too short to contain speech)
async function toWav(blob) {
  const Ctx = window.AudioContext || window.webkitAudioContext;
  const ctx = new Ctx();
  let audio;
  try {
    audio = await ctx.decodeAudioData(await blob.arrayBuffer());
  } finally {
    ctx.close?.();
  }
  if (audio.duration < 0.4) return null;
  const rate = 16000;
  const off = new OfflineAudioContext(1, Math.ceil(audio.duration * rate), rate);
  const src = off.createBufferSource();
  src.buffer = audio;
  src.connect(off.destination);
  src.start();
  const rendered = await off.startRendering();
  return encodeWav(rendered.getChannelData(0), rate);
}

// Starts the microphone. Returns { stop(): Promise<Blob|null>, cancel() }. Stops itself after maxMs.
export async function startRecording({ maxMs = 90000, onAutoStop } = {}) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
  });
  const rec = new MediaRecorder(stream);
  const chunks = [];
  rec.ondataavailable = (e) => e.data?.size && chunks.push(e.data);
  const stopped = new Promise((resolve) => { rec.onstop = resolve; });
  const release = () => { clearTimeout(timer); stream.getTracks().forEach((t) => t.stop()); };
  const timer = setTimeout(() => {
    if (rec.state === "recording") rec.stop();
    onAutoStop?.();
  }, maxMs);
  rec.start();
  return {
    async stop() {
      if (rec.state !== "inactive") rec.stop();
      await stopped;
      release();
      return toWav(new Blob(chunks, { type: rec.mimeType || "audio/webm" }));
    },
    cancel() {
      rec.onstop = null;
      try { if (rec.state !== "inactive") rec.stop(); } catch { /* already stopped */ }
      release();
    },
  };
}

// ---- speaking --------------------------------------------------------------------------------------
// short pieces: quick to start, and every request stays under the server's length limit
export function splitForSpeech(text, max = 450) {
  const sentences = text.match(/[^.।?!\n]+[.।?!]?/g) || [text];
  const parts = [];
  let cur = "";
  for (const raw of sentences) {
    const s = raw.trim();
    if (!s) continue;
    if (cur && cur.length + s.length + 1 > max) { parts.push(cur); cur = ""; }
    cur = cur ? `${cur} ${s}` : s;
    while (cur.length > max) { parts.push(cur.slice(0, max)); cur = cur.slice(max); }
  }
  if (cur) parts.push(cur);
  return parts;
}

// 0.1 s of silence: playing it inside the click unlocks audio on Safari / iOS for the chunks that follow
const SILENCE = "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQAAAAA=";

// Reads `text` aloud with the server voice. Call it directly from a click. Returns a stop() function.
export function speakServer(text, lang, { onEnd, onError, maxParts = 12 } = {}) {
  const parts = splitForSpeech(text).slice(0, maxParts);
  const audio = new Audio(SILENCE);
  audio.play().catch(() => {});
  let stopped = false;
  let url = null;

  const fetchPart = (i) => {
    const p = api.speech.speak(parts[i], lang);
    p.catch(() => {}); // reported below, only when we actually wait for it
    return p;
  };
  const play = (blob) =>
    new Promise((resolve, reject) => {
      if (url) URL.revokeObjectURL(url);
      url = URL.createObjectURL(blob);
      audio.onended = resolve;
      audio.onerror = () => reject(new Error("Audio playback failed"));
      audio.src = url;
      audio.play().catch(reject);
    });

  (async () => {
    let next = fetchPart(0);
    for (let i = 0; i < parts.length; i++) {
      const blob = await next;
      if (stopped) return;
      if (i + 1 < parts.length) next = fetchPart(i + 1); // download the next piece while this one plays
      await play(blob);
      if (stopped) return;
    }
    onEnd?.();
  })().catch((e) => { if (!stopped) onError?.(e); });

  return () => {
    stopped = true;
    audio.pause();
    audio.removeAttribute("src");
    if (url) URL.revokeObjectURL(url);
  };
}