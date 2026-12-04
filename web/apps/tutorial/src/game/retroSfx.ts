/**
 * Tiny zero-dependency Web Audio API 8-bit synth for comedic theater & tutorial cues.
 */
class RetroSfx {
  private ctx: AudioContext | null = null;
  private muted = false;

  setMuted(muted: boolean): void {
    this.muted = muted;
  }

  isMuted(): boolean {
    return this.muted;
  }

  private getContext(): AudioContext | null {
    if (this.muted || typeof window === "undefined") return null;
    try {
      if (!this.ctx) {
        const AudioCtx =
          window.AudioContext ??
          (window as unknown as { webkitAudioContext?: typeof AudioContext })
            .webkitAudioContext;
        if (!AudioCtx) return null;
        this.ctx = new AudioCtx();
      }
      if (this.ctx.state === "suspended") {
        void this.ctx.resume();
      }
      return this.ctx;
    } catch {
      return null;
    }
  }

  private tone(
    freq: number,
    durationSec: number,
    type: OscillatorType = "square",
    volume = 0.04,
    delaySec = 0,
    endFreq?: number,
  ): void {
    const ctx = this.getContext();
    if (!ctx) return;
    try {
      const start = ctx.currentTime + delaySec;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, start);
      if (endFreq !== undefined) {
        osc.frequency.exponentialRampToValueAtTime(
          Math.max(40, endFreq),
          start + durationSec,
        );
      }
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.linearRampToValueAtTime(volume, start + 0.008);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + durationSec);

      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(start);
      osc.stop(start + durationSec + 0.02);
    } catch {
      // Ignore audio failures in restricted/headless contexts.
    }
  }

  step(): void {
    this.tone(260, 0.045, "triangle", 0.03, 0, 310);
  }

  push(): void {
    this.tone(175, 0.075, "square", 0.035, 0, 125);
  }

  bump(): void {
    this.tone(130, 0.09, "sawtooth", 0.035, 0, 75);
  }

  targetLock(): void {
    this.tone(523.25, 0.08, "square", 0.04, 0);
    this.tone(783.99, 0.14, "square", 0.04, 0.06);
  }

  aiSparkle(): void {
    this.tone(440, 0.07, "triangle", 0.04, 0);
    this.tone(554.37, 0.07, "triangle", 0.04, 0.06);
    this.tone(659.25, 0.11, "triangle", 0.04, 0.12);
  }

  swapWhoosh(): void {
    this.tone(330, 0.12, "triangle", 0.045, 0, 660);
    this.tone(660, 0.14, "square", 0.035, 0.1, 440);
  }

  reset(): void {
    this.tone(380, 0.07, "triangle", 0.03, 0, 220);
  }

  win(): void {
    this.tone(523.25, 0.09, "square", 0.045, 0);
    this.tone(659.25, 0.09, "square", 0.045, 0.08);
    this.tone(783.99, 0.09, "square", 0.045, 0.16);
    this.tone(1046.5, 0.22, "square", 0.05, 0.24);
  }

  timeout(): void {
    this.tone(311.13, 0.14, "sawtooth", 0.04, 0);
    this.tone(233.08, 0.22, "sawtooth", 0.04, 0.14);
  }

  zap(): void {
    this.tone(880, 0.08, "sawtooth", 0.045, 0, 220);
    this.tone(660, 0.12, "square", 0.04, 0.06, 990);
  }

  recordScratch(): void {
    this.tone(420, 0.24, "sawtooth", 0.045, 0, 75);
    this.tone(210, 0.18, "triangle", 0.035, 0.08, 65);
  }

  rewind(): void {
    this.tone(280, 0.07, "triangle", 0.04, 0, 560);
    this.tone(440, 0.08, "triangle", 0.04, 0.06, 880);
    this.tone(660, 0.12, "square", 0.035, 0.12, 1180);
  }

  dealWithIt(): void {
    this.tone(392, 0.07, "square", 0.035, 0);
    this.tone(523.25, 0.14, "square", 0.04, 0.08);
  }

  nope(): void {
    this.tone(185, 0.08, "square", 0.04, 0, 140);
    this.tone(155, 0.11, "square", 0.04, 0.09, 110);
  }

  cry(): void {
    this.tone(440, 0.12, "triangle", 0.038, 0, 349.23);
    this.tone(349.23, 0.18, "triangle", 0.038, 0.13, 246.94);
  }
}

export const sfx = new RetroSfx();
