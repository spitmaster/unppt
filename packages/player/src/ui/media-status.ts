/**
 * 观看模式的音视频状态显示（SPEC F2）：只读，不是按钮，不响应点击。
 * - 鼠标移到视频或音频图标上（触屏点一下）：在演绎端控制条的位置出现一条细的进度线和"当前时间 / 总时长"；
 * - 演绎端暂停了：画面中间显示暂停图标（还没播过、已经播完的不显示）；
 * - 该播但没在往前走（这边在缓冲，或演绎端在缓冲）：画面中间显示转圈；
 * - 静音（演绎端静音，或声音被浏览器拦截）：画面右上角显示静音图标。
 * 暂停图标、转圈、静音图标在状态存在期间一直显示。
 */
import { BLOCKED_EVENT, VOLUME_EVENT, activeOf, blockedOf, mutedOf, spanOf, volumeOf } from '../media';
import { barBox, fmt } from './media-bar';

const svg = (body: string) => `<svg viewBox="0 0 16 16" aria-hidden="true">${body}</svg>`;
const PAUSE = svg('<path d="M4 3h3v10H4zM9 3h3v10H9z" fill="currentColor"/>');
const SPIN = svg('<circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="26 12" stroke-linecap="round"/>');
const MUTE = svg('<path d="M2 6h3l4-3v10l-4-3H2z" fill="currentColor"/><path d="M11.2 6.2l3.6 3.6M14.8 6.2l-3.6 3.6" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>');

/** 这个音视频现在是不是隐藏着（隐藏的类名加在它外面某一层上，visibility 会继承下来） */
const hidden = (m: HTMLMediaElement) => m.ownerDocument.defaultView?.getComputedStyle(m).visibility === 'hidden';

/** 缓冲超过这么多毫秒才显示转圈（一闪而过的不显示） */
const SPIN_DELAY = 300;
const EVENTS = ['play', 'pause', 'seeking', 'seeked', 'waiting', 'playing', 'timeupdate', 'durationchange', 'loadedmetadata', 'ended', VOLUME_EVENT, BLOCKED_EVENT];

export interface StatusHost {
  root: HTMLElement;
  /** 该播但没在往前走（这边在缓冲，或演绎端在缓冲） */
  waiting(el: HTMLMediaElement): boolean;
}

interface Item {
  media: HTMLMediaElement;
  /** 鼠标移上去算数的范围：音视频所在的形状 */
  group: Element;
  /** 画面中间的图标（暂停 / 转圈）、右上角的静音图标 */
  center: HTMLElement;
  mute: HTMLElement;
  /** 开始缓冲的时刻（没在缓冲时是 0） */
  waitSince: number;
}

export class MediaStatus {
  private readonly layer: HTMLDivElement;
  private readonly bar: HTMLDivElement;
  private readonly line: HTMLElement;
  private readonly time: HTMLSpanElement;
  private items: Item[] = [];
  /** 进度条正显示着哪一个 */
  private shown?: Item;
  private hideTimer?: ReturnType<typeof setTimeout>;
  private spinTimer?: ReturnType<typeof setTimeout>;
  private cleanup: (() => void)[] = [];

  constructor(private host: StatusHost) {
    const root = host.root, doc = root.ownerDocument;
    this.layer = doc.createElement('div');
    this.layer.className = 'unppt-mstat';
    this.bar = doc.createElement('div');
    this.bar.className = 'unppt-mbar unppt-ro';
    const track = doc.createElement('div');
    track.className = 'unppt-mline';
    this.line = doc.createElement('i');
    track.appendChild(this.line);
    this.time = doc.createElement('span');
    this.bar.append(track, this.time);
    root.append(this.layer, this.bar);
    const update = () => this.refresh();
    for (const ev of EVENTS) root.addEventListener(ev, update, true);
    // 观看模式下页面内容不接收鼠标事件：在根元素上自己判断鼠标是不是在某个音视频上
    const move = (e: PointerEvent) => { if (e.pointerType === 'mouse') this.hover(e.clientX, e.clientY, false); };
    const down = (e: PointerEvent) => { if (e.pointerType !== 'mouse') this.hover(e.clientX, e.clientY, true); };
    const leave = () => this.hideSoon(1200);
    root.addEventListener('pointermove', move);
    root.addEventListener('pointerdown', down);
    root.addEventListener('pointerleave', leave);
    this.cleanup.push(() => {
      for (const ev of EVENTS) root.removeEventListener(ev, update, true);
      root.removeEventListener('pointermove', move);
      root.removeEventListener('pointerdown', down);
      root.removeEventListener('pointerleave', leave);
    });
  }

  /** 新的一页显示出来：给这一页的每个音视频准备图标 */
  attach(page: Element) {
    this.hideBar();
    this.layer.textContent = '';
    const doc = this.host.root.ownerDocument;
    const icon = () => this.layer.appendChild(doc.createElement('i'));
    this.items = [];
    for (const media of Array.from(page.querySelectorAll('video,audio')) as HTMLMediaElement[]) {
      const group = media.closest('[data-link="media"]') ?? media.closest('[data-uid]');
      if (!group || media.classList.contains('unppt-full')) continue;
      const mute = icon();
      mute.innerHTML = MUTE;
      this.items.push({ media, group, center: icon(), mute, waitSince: 0 });
    }
    this.refresh();
  }

  /** 状态变了、窗口大小变了：重新决定显示哪些图标、摆在哪里，更新进度 */
  refresh() {
    const rr = this.host.root.getBoundingClientRect();
    const now = performance.now();
    let wake = 0;
    for (const it of this.items) {
      const a = activeOf(it.media);
      const [st, end] = spanOf(a);
      const played = !a.paused || a.currentTime > st + 0.01;
      // 隐藏着的（动画还没让它出现、设了"放映时隐藏"的图标）不显示；全屏播放的副本盖在整页上，照常显示
      const visible = a !== it.media || !hidden(it.media);
      const waiting = visible && this.host.waiting(it.media);
      if (!waiting) it.waitSince = 0;
      else if (!it.waitSince) it.waitSince = now;
      const spin = waiting && now - it.waitSince >= SPIN_DELAY;
      if (waiting && !spin) wake = Math.max(wake, SPIN_DELAY - (now - it.waitSince) + 10);
      // 声音被拦截、连静音都不让播的（Chrome 里的音频）也是停着的，但不是演绎端暂停：只显示静音图标
      const paused = visible && !waiting && a.paused && played && !a.ended && a.currentTime < end - 0.1 && !blockedOf(a);
      const silent = visible && (blockedOf(a) || (played && (mutedOf(it.media) || volumeOf(it.media) === 0)));
      const r = (a !== it.media ? a : it.group).getBoundingClientRect();
      const x = r.left - rr.left, y = r.top - rr.top;
      const size = Math.max(20, Math.min(44, Math.min(r.width, r.height) * 0.5));
      it.center.className = spin ? 'unppt-show unppt-spin' : paused ? 'unppt-show' : '';
      if (spin || paused) {
        it.center.innerHTML = spin ? SPIN : PAUSE;
        Object.assign(it.center.style, { left: `${x + (r.width - size) / 2}px`, top: `${y + (r.height - size) / 2}px`, width: `${size}px`, height: `${size}px` });
      }
      it.mute.className = silent ? 'unppt-show' : '';
      if (silent) {
        // 小图标（音频的喇叭）上放不下：骑在右上角
        const small = Math.min(r.width, r.height) < 60;
        Object.assign(it.mute.style, { left: `${x + r.width - (small ? 10 : 26)}px`, top: `${y + (small ? -10 : 6)}px`, width: '20px', height: '20px' });
      }
    }
    if (this.spinTimer !== undefined) clearTimeout(this.spinTimer);
    this.spinTimer = wake ? setTimeout(() => this.refresh(), wake) : undefined;
    const it = this.shown;
    if (it) {
      const a = activeOf(it.media);
      const [st, end] = spanOf(a);
      const len = isFinite(end) ? end - st : 0;
      this.line.style.width = `${len > 0 ? Math.max(0, Math.min(1, (a.currentTime - st) / len)) * 100 : 0}%`;
      this.time.textContent = `${fmt(a.currentTime - st)} / ${fmt(len)}`;
    }
  }

  destroy() {
    for (const c of this.cleanup) c();
    this.hideBar();
    if (this.spinTimer !== undefined) clearTimeout(this.spinTimer);
    this.layer.remove();
    this.bar.remove();
  }

  /** 鼠标（或手指点的位置）在哪个音视频上就显示它的进度；touch：没有"移开"，3 秒后自动隐藏 */
  private hover(cx: number, cy: number, touch: boolean) {
    const hit = this.items.find((it) => {
      if (hidden(it.media)) return false;
      const r = it.group.getBoundingClientRect();
      return cx >= r.left && cx <= r.right && cy >= r.top && cy <= r.bottom;
    });
    if (!hit) { if (this.shown && this.hideTimer === undefined) this.hideSoon(touch ? 0 : 1200); return; }
    this.cancelHide();
    if (this.shown !== hit) {
      this.shown = hit;
      const box = barBox(hit.group.getBoundingClientRect(), this.host.root.getBoundingClientRect());
      Object.assign(this.bar.style, { left: `${box.left}px`, top: `${box.top}px`, width: `${box.width}px` });
      this.bar.classList.add('unppt-show');
      this.refresh();
    }
    if (touch) this.hideSoon(3000);
  }

  private hideBar() {
    this.cancelHide();
    this.shown = undefined;
    this.bar.classList.remove('unppt-show');
  }

  private hideSoon(ms: number) {
    this.cancelHide();
    this.hideTimer = setTimeout(() => this.hideBar(), ms);
  }

  private cancelHide() {
    if (this.hideTimer !== undefined) clearTimeout(this.hideTimer);
    this.hideTimer = undefined;
  }
}
