/**
 * 直播课同步里除了"第几页第几步"以外的部分（SPEC F2）：触发器播到第几组、黑屏/白屏、页面上音视频的状态。
 * 演绎端：这些一变化就通知播放器发 change 事件（状态里带着它们），有音视频在播时定时再发（心跳）；
 * 观看端：sync 时按状态对齐，音视频交给 MediaFollower 持续跟随。
 */
import type { AnimAction, DeckSlide, MediaState, PlayerState } from '../../../format/src/index';
import { BLOCKED_EVENT, VOLUME_EVENT, activeOf, blockedOf, mutedOf, spanOf, volumeOf } from '../media';
import type { BlankScreen } from '../ui/blank-screen';
import { MediaFollower } from './media-follow';

/** 状态里的附加部分 */
export type LiveExtras = Pick<PlayerState, 'blank' | 'triggers' | 'media'>;

export interface LiveHost {
  root: HTMLElement;
  page(): HTMLElement | undefined;
  data(): DeckSlide | undefined;
  /** 播一组触发器动作：animated 为 false 时直接到结束状态 */
  play(steps: AnimAction[], animated: boolean): void;
  /** 附加部分有变化（发 change 事件） */
  changed(): void;
  /** 声音被浏览器拦截了（发 soundblocked 事件） */
  blocked(): void;
  /** 对齐过的时钟此刻的毫秒数；宿主没给时钟时是 undefined */
  clock(): number | undefined;
  /** 观看模式 */
  watch: boolean;
  blank: BlankScreen;
}

/** 音视频的事件引起的 change 最多这么多毫秒发一次（拖进度时限频；最后一次变化一定会发出去） */
const MEDIA_THROTTLE = 250;
/** 有音视频在播时，演绎端每隔这么多毫秒发一次 change（心跳） */
const HEARTBEAT = 3000;
/** 这些事件说明音视频的状态变了。媒体事件不冒泡，在根元素上用捕获阶段监听：全屏播放的副本、后来才加进来的也能收到 */
const MEDIA_EVENTS = ['play', 'pause', 'seeked', 'waiting', 'playing', 'durationchange', 'ended', VOLUME_EVENT];

export class LiveState {
  /** 每个触发器已经播到第几组（换页时清零） */
  private triggerIdx = new Map<string, number>();
  private mediaTimer?: ReturnType<typeof setTimeout>;
  private lastMediaEmit = -Infinity;
  private heartbeat?: ReturnType<typeof setInterval>;
  private follower: MediaFollower;
  private cleanup: (() => void)[] = [];

  constructor(private host: LiveHost) {
    this.follower = new MediaFollower(host.watch);
    const root = host.root;
    // 只管当前页里的（含全屏播放的副本）：动画声音、跨页的背景音乐、正在换出去的旧页不算
    const onMedia = (e: Event) => { if (isMedia(e.target) && this.host.page()?.contains(e.target as Node)) this.notify(); };
    const onBlocked = () => { this.host.blocked(); this.notify(); };
    for (const ev of MEDIA_EVENTS) root.addEventListener(ev, onMedia, true);
    root.addEventListener(BLOCKED_EVENT, onBlocked, true);
    this.cleanup.push(() => {
      for (const ev of MEDIA_EVENTS) root.removeEventListener(ev, onMedia, true);
      root.removeEventListener(BLOCKED_EVENT, onBlocked, true);
    });
    // 心跳只由演绎端发：中途卡过的观看端靠它校正
    if (!host.watch) this.heartbeat = setInterval(() => { if (this.media().some((m) => !activeOf(m.el).paused)) this.host.changed(); }, HEARTBEAT);
  }

  destroy() {
    for (const c of this.cleanup) c();
    if (this.heartbeat !== undefined) clearInterval(this.heartbeat);
    if (this.mediaTimer !== undefined) clearTimeout(this.mediaTimer);
    this.follower.reset();
  }

  /** 新的一页显示出来：触发器清零，原来那一页的音视频不再跟 */
  enter() {
    this.triggerIdx = new Map();
    this.follower.reset();
  }

  /** 这个音视频该播但没在往前走（这边在缓冲，或演绎端在缓冲） */
  waiting(el: HTMLMediaElement): boolean {
    return this.follower.waiting(el);
  }

  /** 音视频的状态变了：过一小会儿发 change（连续变化时限频，最后一次一定发） */
  private notify() {
    if (this.mediaTimer !== undefined) return;
    const wait = Math.max(50, this.lastMediaEmit + MEDIA_THROTTLE - performance.now());
    this.mediaTimer = setTimeout(() => {
      this.mediaTimer = undefined;
      this.lastMediaEmit = performance.now();
      this.host.changed();
    }, wait);
  }

  /** 点击了某个元素：是触发器就播它的下一组动作 */
  fire(target: Element, stop: Element): boolean {
    const triggers = this.host.data()?.triggers;
    if (!triggers || !triggers.length) return false;
    for (let el: Element | null = target; el && el !== stop; el = el.parentElement) {
      const uid = el.getAttribute('data-uid');
      const tr = uid ? triggers.find((x) => x.uid === uid) : undefined;
      if (!tr) continue;
      const i = this.triggerIdx.get(tr.uid) ?? 0;
      if (i >= tr.steps.length) return true;
      this.host.play(tr.steps[i], true);
      this.triggerIdx.set(tr.uid, i + 1);
      this.host.changed();
      return true;
    }
    return false;
  }

  extras(): LiveExtras {
    const out: LiveExtras = {};
    const blank = this.host.blank.color;
    if (blank) out.blank = blank;
    if (this.triggerIdx.size) out.triggers = Object.fromEntries(this.triggerIdx);
    const clock = this.host.clock();
    const initial = this.host.data()?.volume ?? [];
    const media: MediaState[] = [];
    for (const { uid, el } of this.media()) {
      const a = activeOf(el);
      const init = initial.find((v) => v.uid === uid);
      const volume = volumeOf(el), muted = mutedOf(el);
      // 播放过的（在播，或位置不在开头），或者音量、静音被调过的
      const touched = volume !== (init?.value ?? 1) || muted !== !!init?.muted;
      if (a.paused && !(a.currentTime > 0) && !touched && !blockedOf(a)) continue;
      const [st, end] = spanOf(a);
      const playing = !a.paused;
      const m: MediaState = { uid, playing, time: round2(a.currentTime) };
      if (isFinite(end)) m.duration = round2(end - st);
      if (st) m.start = st;
      m.volume = volume;
      if (muted) m.muted = true;
      if (playing && clock !== undefined) m.at = Math.round(clock);
      if (playing && !a.ended && (a.readyState < 3 || a.seeking)) m.buffering = true;
      if (blockedOf(a)) m.blocked = true;
      media.push(m);
    }
    if (media.length) out.media = media;
    return out;
  }

  /** 按演绎端的状态对齐：触发器正好下一组时播动画，落后多组时直接到结果；黑屏；音视频 */
  apply(t: LiveExtras) {
    const triggers = this.host.data()?.triggers ?? [];
    for (const [uid, want] of Object.entries(t.triggers ?? {})) {
      const tr = triggers.find((x) => x.uid === uid);
      if (!tr) continue;
      const cur = this.triggerIdx.get(uid) ?? 0;
      const n = Math.min(want, tr.steps.length);
      for (let i = cur; i < n; i++) this.host.play(tr.steps[i], i === n - 1 && n === cur + 1);
      if (n > cur) this.triggerIdx.set(uid, n);
    }
    if (t.blank) this.host.blank.show(t.blank);
    else this.host.blank.hide();
    const els = new Map(this.media().map((m) => [m.uid, m.el]));
    const clock = this.host.clock();
    for (const m of t.media ?? []) {
      const el = els.get(m.uid);
      if (el) this.follower.apply(el, m, clock);
    }
  }

  /** 页面上的音视频和它们所在形状的编号 */
  private media(): { uid: string; el: HTMLMediaElement }[] {
    const page = this.host.page();
    const out: { uid: string; el: HTMLMediaElement }[] = [];
    if (!page) return out;
    for (const el of Array.from(page.querySelectorAll('video,audio')) as HTMLMediaElement[]) {
      const uid = el.closest('[data-uid]')?.getAttribute('data-uid');
      if (uid) out.push({ uid, el });
    }
    return out;
  }
}

const round2 = (v: number) => Math.round(v * 100) / 100;

function isMedia(t: EventTarget | null): boolean {
  const name = (t as Element | null)?.nodeName;
  return name === 'VIDEO' || name === 'AUDIO';
}
