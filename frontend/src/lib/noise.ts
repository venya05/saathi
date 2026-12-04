// RNNoise (WASM) noise filter in the mic pipeline, after the browser's own noiseSuppression/echoCancellation and
// before the 16 kHz PCM16 frames go to the server. On by default; the choice is kept in this browser.
// Package: @sapphi-red/web-noise-suppressor (MIT), RNNoise from xiph/rnnoise. Files are served from this site.
import { useSyncExternalStore } from 'react'
import { loadRnnoise, RnnoiseWorkletNode } from '@sapphi-red/web-noise-suppressor'
import rnnoiseWorkletUrl from '@sapphi-red/web-noise-suppressor/rnnoiseWorklet.js?url'
import rnnoiseWasmUrl from '@sapphi-red/web-noise-suppressor/rnnoise.wasm?url'
import rnnoiseSimdWasmUrl from '@sapphi-red/web-noise-suppressor/rnnoise_simd.wasm?url'

/** RNNoise only works at 48 kHz; the mic AudioContext uses this rate when the filter is on. */
export const RNNOISE_RATE = 48000
const KEY = 'saathi.noise_filter'

let enabled = (() => { try { return localStorage.getItem(KEY) !== 'off' } catch { return true } })()
const subs = new Set<() => void>()

export const noiseFilterOn = () => enabled
export function setNoiseFilter(on: boolean) {
  enabled = on
  try { localStorage.setItem(KEY, on ? 'on' : 'off') } catch { /* private mode */ }
  subs.forEach((f) => f())
}
export function useNoiseFilter(): boolean {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f) } }, noiseFilterOn)
}

let wasm: Promise<ArrayBuffer> | null = null

/** Insert RNNoise after `src` in ctx (must run at 48 kHz). Returns the node to read from, or null if unavailable. */
export async function addRnnoise(ctx: AudioContext, src: AudioNode): Promise<RnnoiseWorkletNode | null> {
  if (ctx.sampleRate !== RNNOISE_RATE) return null
  try {
    wasm ??= loadRnnoise({ url: rnnoiseWasmUrl, simdUrl: rnnoiseSimdWasmUrl })
    const [binary] = await Promise.all([wasm, ctx.audioWorklet.addModule(rnnoiseWorkletUrl)])
    const node = new RnnoiseWorkletNode(ctx, { wasmBinary: binary, maxChannels: 1 })
    src.connect(node)
    return node
  } catch (e) {
    wasm = null
    console.warn('Noise filter unavailable, sending the mic without it', e)
    return null
  }
}
