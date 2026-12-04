// Mic capture -> PCM16 16 kHz frames, and PCM16 24 kHz playback with instant flush (barge-in).
// Both run in AudioWorklets (inlined as Blob URLs) so the main thread never blocks audio.
import type { RnnoiseWorkletNode } from '@sapphi-red/web-noise-suppressor'
import { addRnnoise, noiseFilterOn, RNNOISE_RATE } from './noise'

const CAPTURE_WORKLET = `
class Capture extends AudioWorkletProcessor {
  constructor(opts) {
    super();
    this.target = 16000;
    this.step = sampleRate / this.target;   // input samples per output sample
    this.pos = 0;                            // fractional read position
    this.acc = 0; this.n = 0;                // box-filter accumulator
    this.frame = new Int16Array(640);        // 40 ms @ 16 kHz
    this.fi = 0; this.sumsq = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      this.acc += ch[i]; this.n++;
      this.pos += 1;
      if (this.pos >= this.step) {
        this.pos -= this.step;
        let s = this.acc / this.n; this.acc = 0; this.n = 0;
        s = Math.max(-1, Math.min(1, s));
        this.sumsq += s * s;
        this.frame[this.fi++] = s < 0 ? s * 0x8000 : s * 0x7fff;
        if (this.fi === this.frame.length) {
          const level = Math.sqrt(this.sumsq / this.frame.length);
          const out = this.frame.buffer.slice(0);
          this.port.postMessage({ pcm: out, level }, [out]);
          this.fi = 0; this.sumsq = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor('saathi-capture', Capture);
`

const PLAYER_WORKLET = `
class Player extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(24000 * 60);   // 60 s ring buffer
    this.r = 0; this.w = 0; this.playing = false; this.gain = 1; this.target = 1;
    this.port.onmessage = (e) => {
      const m = e.data;
      if (m.type === 'push') {
        const s = m.samples;
        for (let i = 0; i < s.length; i++) { this.buf[this.w] = s[i]; this.w = (this.w + 1) % this.buf.length; }
      } else if (m.type === 'flush') {
        this.r = this.w;
      } else if (m.type === 'gain') {
        this.target = m.value;
      }
    };
    this.tick = 0;
  }
  process(_, outputs) {
    const out = outputs[0][0];
    let sumsq = 0, had = false;
    for (let i = 0; i < out.length; i++) {
      this.gain += (this.target - this.gain) * 0.02;   // smooth ducking, no clicks
      if (this.r !== this.w) {
        const v = this.buf[this.r] * this.gain; this.r = (this.r + 1) % this.buf.length;
        out[i] = v; sumsq += v * v; had = true;
      } else out[i] = 0;
    }
    for (let c = 1; c < outputs[0].length; c++) outputs[0][c].set(out);
    if (had !== this.playing) { this.playing = had; this.port.postMessage({ type: 'playing', value: had }); }
    if (++this.tick % 8 === 0) this.port.postMessage({ type: 'level', value: Math.sqrt(sumsq / out.length) });
    return true;
  }
}
registerProcessor('saathi-player', Player);
`

function workletUrl(code: string): string {
  return URL.createObjectURL(new Blob([code], { type: 'application/javascript' }))
}

export type NoiseFilterState = 'on' | 'off' | 'unavailable'

export class MicCapture {
  // Create inside the click handler, before any await, so the context is allowed to run.
  // The RNNoise filter needs 48 kHz; the capture worklet resamples whatever the rate is to 16 kHz.
  private readonly denoise = noiseFilterOn()
  private ctx = new AudioContext(this.denoise ? { sampleRate: RNNOISE_RATE } : undefined)
  private stream?: MediaStream
  private node?: AudioWorkletNode
  private rnnoise?: RnnoiseWorkletNode | null
  /** Whether RNNoise is in the pipeline for this capture (known once start() resolves). */
  filter: NoiseFilterState = 'off'

  /** onFrame gets 40 ms PCM16 16 kHz mono frames; onLevel gets RMS 0..1 per frame. */
  async start(onFrame: (pcm: ArrayBuffer) => void, onLevel: (rms: number) => void): Promise<void> {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { noiseSuppression: true, echoCancellation: true, autoGainControl: true, channelCount: 1 },
    })
    if (this.ctx.state === 'suspended') await this.ctx.resume()
    await this.ctx.audioWorklet.addModule(workletUrl(CAPTURE_WORKLET))
    const src = this.ctx.createMediaStreamSource(this.stream)
    // Browser noiseSuppression/echoCancellation first (getUserMedia above), then RNNoise, then 16 kHz PCM16.
    this.rnnoise = this.denoise ? await addRnnoise(this.ctx, src) : null
    this.filter = !this.denoise ? 'off' : this.rnnoise ? 'on' : 'unavailable'
    this.node = new AudioWorkletNode(this.ctx, 'saathi-capture')
    this.node.port.onmessage = (e) => {
      onFrame(e.data.pcm as ArrayBuffer)
      onLevel(e.data.level as number)
    }
    ;(this.rnnoise ?? src).connect(this.node)
    // Worklet must be pulled by the graph; route through a muted gain so nothing is heard.
    const mute = this.ctx.createGain()
    mute.gain.value = 0
    this.node.connect(mute).connect(this.ctx.destination)
  }

  stop(): void {
    this.stream?.getTracks().forEach((t) => t.stop())
    this.node?.disconnect()
    this.rnnoise?.destroy()
    void this.ctx.close()
  }
}

export class Player {
  // Create inside the click handler, before any await (autoplay policy).
  private ctx = new AudioContext({ sampleRate: 24000 })
  private node?: AudioWorkletNode
  playing = false
  onPlaying?: (playing: boolean) => void
  onLevel?: (rms: number) => void

  async start(): Promise<void> {
    if (this.ctx.state === 'suspended') await this.ctx.resume()
    await this.ctx.audioWorklet.addModule(workletUrl(PLAYER_WORKLET))
    this.node = new AudioWorkletNode(this.ctx, 'saathi-player', { outputChannelCount: [1] })
    this.node.port.onmessage = (e) => {
      if (e.data.type === 'playing') {
        this.playing = e.data.value
        this.onPlaying?.(this.playing)
      } else if (e.data.type === 'level') this.onLevel?.(e.data.value)
    }
    this.node.connect(this.ctx.destination)
  }

  /** Queue PCM16 24 kHz mono bytes from the server. */
  push(pcm16: ArrayBuffer): void {
    const i16 = new Int16Array(pcm16)
    const f32 = new Float32Array(i16.length)
    for (let i = 0; i < i16.length; i++) f32[i] = i16[i] / 0x8000
    this.node?.port.postMessage({ type: 'push', samples: f32 }, [f32.buffer])
  }

  /** Barge-in: drop everything queued, immediately. */
  flush(): void {
    this.node?.port.postMessage({ type: 'flush' })
    this.setGain(1)
  }

  setGain(value: number): void {
    this.node?.port.postMessage({ type: 'gain', value })
  }

  stop(): void {
    this.node?.disconnect()
    void this.ctx.close()
  }
}

// ---- base64 PCM helpers (console whispers and take-over voice travel as JSON) ----
export function toBase64(buf: ArrayBuffer): string {
  const b = new Uint8Array(buf)
  let s = ''
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode(...b.subarray(i, i + 0x8000))
  return btoa(s)
}

export function fromBase64(b64: string): ArrayBuffer {
  const s = atob(b64)
  const b = new Uint8Array(s.length)
  for (let i = 0; i < s.length; i++) b[i] = s.charCodeAt(i)
  return b.buffer
}

/** Join PCM16 chunks into one buffer. */
export function concatPcm(chunks: ArrayBuffer[]): ArrayBuffer {
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.byteLength, 0))
  let o = 0
  for (const c of chunks) { out.set(new Uint8Array(c), o); o += c.byteLength }
  return out.buffer
}

/** Play a short PCM16 mono clip (a voice whisper) at its own sample rate. Call from a click (autoplay rules). */
export async function playPcm16(pcm: ArrayBuffer, rate: number): Promise<void> {
  const ctx = new AudioContext()
  const i16 = new Int16Array(pcm)
  const buf = ctx.createBuffer(1, Math.max(1, i16.length), rate)
  const ch = buf.getChannelData(0)
  for (let i = 0; i < i16.length; i++) ch[i] = i16[i] / 0x8000
  const src = ctx.createBufferSource()
  src.buffer = buf
  src.connect(ctx.destination)
  await new Promise<void>((resolve) => { src.onended = () => resolve(); src.start() })
  await ctx.close()
}
