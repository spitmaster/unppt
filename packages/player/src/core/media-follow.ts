/**
 * 直播课观看端：让页面上的音视频跟着演绎端的状态走（SPEC F2"音视频同步"）。
 * 收到状态时对齐播放 / 暂停、音量、静音；播放期间定时把自己的位置和"演绎端此刻应该在的位置"比较：
 * 小偏差不动，中等偏差微调播放速度追上，大偏差才跳。自己缓冲卡住、恢复以后按同样的规则自动追。
 */
import type { MediaState } from '../../../format/src/index';
import { activeOf, pauseMedia, playMedia, setMuted, setVolume, spanOf, stopMedia, volumeOf, mutedOf } from '../media';

/** 相差不到这么多秒不动（实测：两个页面正常播放时位置差的抖动在 0.1 秒以内，见 SPEC） */
export const DRIFT_SMALL = 0.3;
/** 相差这么多秒以上直接跳 */
export const DRIFT_BIG = 2;
/** 追赶时播放速度调快 / 调慢的比例 */
export const CATCH_RATE = 0.08;
/** 追到相差这么多秒以内恢复原速 */
const DRIFT_DONE = 0.08;
/** 暂停时位置相差这么多秒以上就对齐 */
const PAUSED_TOLERANCE = 0.1;
/** 多久比较一次（毫秒） */
const TICK = 250;

interface Target {
  playing: boolean;
  /** 演绎端的位置（秒）和它对应的本机时刻（performance.now 的毫秒） */
  time: number;
  base: number;
  /** 演绎端自己在缓冲：这边停在同一个位置等它（不往后推、不重新播） */
  frozen: boolean;
  /** 刚开始播：第一次比较时差得多就直接跳一次（起播有延迟，这时跳一下听不出来），不慢慢追 */
  fresh: boolean;
  /** 正在调速追赶 */
  adjusting: boolean;
  /** 这个时刻（performance.now）之前不比较：刚跳过，等它稳定 */
  quietUntil: number;
  /** 上一次重新开始播放的时刻 */
  retriedAt: number;
}

export class MediaFollower {
  private targets = new Map<HTMLMediaElement, Target>();
  private timer?: ReturnType<typeof setInterval>;

  /** retry：被浏览器暂停了要不要自己重新播（观看模式要；演绎模式下用户可以自己暂停，不重播） */
  constructor(private retry: boolean) {}

  /** 换页：原来那一页的音视频不再跟 */
  reset() {
    for (const el of this.targets.keys()) setRate(activeOf(el), 1);
    this.targets.clear();
    this.stop();
  }

  /** 收到演绎端的状态。clock：对齐过的时钟此刻的毫秒数（没给时钟时是 undefined） */
  apply(el: HTMLMediaElement, m: MediaState, clock: number | undefined) {
    // 课堂音量、静音：只有状态里带了音量的（新版演绎端）才照着设
    if (m.volume !== undefined) {
      if (volumeOf(el) !== m.volume) setVolume(el, m.volume);
      if (mutedOf(el) !== !!m.muted) setMuted(el, !!m.muted);
    }
    // 状态在路上走了多久：两端对齐了时钟才知道，否则从收到的这一刻起算
    const age = m.playing && clock !== undefined && m.at !== undefined ? Math.max(0, clock - m.at) : 0;
    const now = performance.now();
    const old = this.targets.get(el);
    const t: Target = { playing: m.playing, time: m.time, base: now - age, frozen: m.playing && !!m.buffering, fresh: old?.fresh ?? false, adjusting: old?.adjusting ?? false, quietUntil: old?.quietUntil ?? 0, retriedAt: old?.retriedAt ?? 0 };
    this.targets.set(el, t);
    try {
      if (t.frozen) {
        // 演绎端在缓冲（比如刚点了播放、还没真正播起来）：停在它的位置上等下一条状态
        if (!activeOf(el).paused) pauseMedia(el);
        const a = activeOf(el);
        setRate(a, 1);
        t.adjusting = false;
        if (Math.abs(a.currentTime - m.time) > PAUSED_TOLERANCE) a.currentTime = m.time;
        this.start();
      } else if (m.playing) {
        if (activeOf(el).paused) {
          // 从停着的状态开始播：先摆到位置上
          const want = this.expected(el, t, now);
          if (Math.abs(el.currentTime - want) > PAUSED_TOLERANCE) el.currentTime = want;
          playMedia(el);
          t.quietUntil = now + 500;
          t.fresh = true;
        }
        this.start();
      } else {
        const [, end] = spanOf(el);
        // 演绎端全屏播放的视频播完了（副本已经去掉）：这边的副本也去掉
        if (activeOf(el) !== el && m.time >= end - 0.3) stopMedia(el);
        else if (!activeOf(el).paused) pauseMedia(el);
        const a = activeOf(el);
        setRate(a, 1);
        t.adjusting = false;
        if (Math.abs(a.currentTime - m.time) > PAUSED_TOLERANCE) a.currentTime = m.time;
      }
    } catch { /* 浏览器可能阻止自动播放 */ }
  }

  /** 该播但没在往前走：演绎端在缓冲（这边停着等），或者这边自己在缓冲（观看模式的状态显示用来画转圈） */
  waiting(el: HTMLMediaElement): boolean {
    const t = this.targets.get(el);
    const a = activeOf(el);
    if (t?.playing && t.frozen) return true;
    return !a.paused && !a.ended && (a.seeking || a.readyState < 3);
  }

  /** 演绎端此刻应该在的位置（秒）：循环播放的按能播的范围折回，否则不超过结尾 */
  private expected(el: HTMLMediaElement, t: Target, now: number): number {
    if (!t.playing || t.frozen) return t.time;
    const [st, end] = spanOf(el);
    let x = t.time + (now - t.base) / 1000;
    if (x > end) x = el.loop && end > st ? st + ((x - st) % (end - st)) : end;
    return x;
  }

  private start() {
    if (this.timer === undefined) this.timer = setInterval(() => this.tick(), TICK);
  }

  private stop() {
    if (this.timer !== undefined) clearInterval(this.timer);
    this.timer = undefined;
  }

  private tick() {
    const now = performance.now();
    let active = false;
    for (const [el, t] of this.targets) {
      if (!t.playing) continue;
      if (!el.isConnected) { this.targets.delete(el); continue; }
      active = true;
      const a = activeOf(el);
      const [, end] = spanOf(el);
      const want = this.expected(el, t, now);
      if (t.frozen) continue;
      if (a.paused) {
        // 不该停却停了（浏览器暂停了它）：演绎端还没播到结尾就重新播，一秒最多一次
        if (!this.retry) { this.targets.delete(el); continue; }
        if ((el.loop || want < end - 0.3) && now - t.retriedAt > 1000) {
          t.retriedAt = now;
          t.fresh = true;
          t.quietUntil = now + 500;
          try { if (Math.abs(a.currentTime - want) > DRIFT_SMALL) a.currentTime = want; playMedia(el); } catch { /* 忽略 */ }
        }
        continue;
      }
      // 正在缓冲、正在跳、刚跳过：先不比
      if (a.seeking || a.readyState < 3 || now < t.quietUntil) continue;
      let d = want - a.currentTime;
      if (el.loop) {
        // 循环播放：在折回点两边时取近的那个方向
        const [st] = spanOf(el);
        const len = end - st;
        if (isFinite(len) && len > 0) { if (d > len / 2) d -= len; else if (d < -len / 2) d += len; }
      }
      const abs = Math.abs(d);
      const fresh = t.fresh;
      t.fresh = false;
      if (abs >= DRIFT_BIG || (fresh && abs >= DRIFT_SMALL)) {
        try { a.currentTime = want; } catch { /* 忽略 */ }
        setRate(a, 1);
        t.adjusting = false;
        t.quietUntil = now + 1000;
      } else if (t.adjusting ? abs > DRIFT_DONE : abs >= DRIFT_SMALL) {
        t.adjusting = true;
        setRate(a, d > 0 ? 1 + CATCH_RATE : 1 - CATCH_RATE);
      } else {
        t.adjusting = false;
        setRate(a, 1);
      }
    }
    if (!active) this.stop();
  }
}

function setRate(m: HTMLMediaElement, rate: number) {
  try { if (m.playbackRate !== rate) m.playbackRate = rate; } catch { /* 忽略 */ }
}
