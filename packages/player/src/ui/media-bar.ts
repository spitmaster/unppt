/**
 * 音视频控制条：和 PowerPoint 放映时一样，鼠标移到视频或音频图标上时在它下方出现（触屏上点一下出现）：
 * 播放/暂停、拖动进度、当前时间 / 总时长、喇叭按钮。点在控制条上不会翻页；剪裁过的媒体只在剪裁范围里拖动。
 * 喇叭按钮：点它切换静音；鼠标移到它上面（触屏点一下）在正上方弹出竖向的音量滑块，只改这一个音视频的音量。
 */
import { VOLUME_EVENT, blockedOf, justUnblocked, mutedOf, setMuted, setVolume, toggleMedia, volumeOf } from '../media';

/** 喇叭图标：有声时显示声波，静音时显示叉 */
const SPEAKER = '<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d="M2 6h3l4-3v10l-4-3H2z" fill="currentColor"/>'
  + '<path class="unppt-von" d="M11 5.6a3.4 3.4 0 0 1 0 4.8M12.7 3.7a6 6 0 0 1 0 8.6" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>'
  + '<path class="unppt-voff" d="M11.2 6.2l3.6 3.6M14.8 6.2l-3.6 3.6" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>';
/** 音量滑块弹出框的高度（像素，和 css.ts 里 .unppt-vpop 的高度一致） */
const POP_H = 96;

/** 浏览器让不让网页调音量：iOS 上的 Safari 等只能静音，volume 写了不生效 */
function canSetVolume(doc: Document): boolean {
  try {
    const a = doc.createElement('audio');
    a.volume = 0.5;
    return a.volume === 0.5;
  } catch { return false; }
}

/** 控制条放在哪里（相对根元素的像素）：媒体下方；下方放不下时放在媒体底部里面（媒体伸出页面底边时贴着页面底边，不能跑到画面外） */
export function barBox(r: DOMRect, rr: DOMRect): { left: number; top: number; width: number } {
  const width = Math.max(r.width, 200);
  const left = Math.min(Math.max(0, r.left - rr.left + (r.width - width) / 2), Math.max(0, rr.width - width));
  const below = r.bottom - rr.top + 4;
  const top = below + 30 <= rr.height ? below : Math.max(0, Math.min(r.bottom - rr.top, rr.height) - 34);
  return { left, top, width };
}

/** 秒数写成 分:秒 */
export const fmt = (s: number) => {
  if (!isFinite(s) || s < 0) s = 0;
  const m = Math.floor(s / 60), r = Math.floor(s % 60);
  return `${m}:${r < 10 ? '0' : ''}${r}`;
};

export class MediaBar {
  private readonly bar: HTMLDivElement;
  private readonly btn: HTMLButtonElement;
  private readonly seek: HTMLInputElement;
  private readonly time: HTMLSpanElement;
  private readonly vol: HTMLDivElement;
  private readonly volBtn: HTMLButtonElement;
  private readonly volRange: HTMLInputElement;
  /** 触屏上这一下点击刚把音量滑块点出来：这一下不切换静音 */
  private volJustOpened = false;
  private media?: HTMLMediaElement;
  private hideTimer?: ReturnType<typeof setTimeout>;
  private readonly update = () => this.refresh();

  constructor(private root: HTMLElement) {
    const doc = root.ownerDocument;
    this.bar = doc.createElement('div');
    this.bar.className = 'unppt-mbar';
    this.btn = doc.createElement('button');
    this.btn.type = 'button';
    this.btn.setAttribute('aria-label', '播放 / 暂停');
    this.seek = doc.createElement('input');
    this.seek.type = 'range';
    this.seek.min = '0';
    this.seek.max = '1000';
    this.seek.value = '0';
    this.seek.setAttribute('aria-label', '进度');
    this.time = doc.createElement('span');
    this.vol = doc.createElement('div');
    this.vol.className = 'unppt-vol';
    this.volBtn = doc.createElement('button');
    this.volBtn.type = 'button';
    this.volBtn.innerHTML = SPEAKER;
    const pop = doc.createElement('div');
    pop.className = 'unppt-vpop';
    this.volRange = doc.createElement('input');
    this.volRange.type = 'range';
    this.volRange.min = '0';
    this.volRange.max = '100';
    this.volRange.setAttribute('aria-label', '音量');
    pop.appendChild(this.volRange);
    this.vol.append(this.volBtn, pop);
    this.bar.append(this.btn, this.seek, this.time, this.vol);
    root.appendChild(this.bar);
    this.bindVolume(canSetVolume(doc));
    // 控制条上的操作不翻页
    for (const ev of ['click', 'pointerdown', 'touchstart', 'touchend'] as const) this.bar.addEventListener(ev, (e) => e.stopPropagation());
    this.bar.addEventListener('pointerenter', () => this.cancelHide());
    // 触屏没有"移开"：手指抬起后多留一会儿，来得及接着点
    this.bar.addEventListener('pointerleave', (e) => this.hideSoon(e.pointerType === 'mouse' ? 1200 : 3000));
    this.btn.addEventListener('click', () => {
      const m = this.media;
      if (!m) return;
      toggleMedia(m);
    });
    this.seek.addEventListener('input', () => {
      const m = this.media;
      if (!m) return;
      const [a, b] = this.span(m);
      if (b > a) m.currentTime = a + ((b - a) * Number(this.seek.value)) / 1000;
    });
  }

  /** slider：浏览器能调音量时才弹滑块，否则只有静音按钮 */
  private bindVolume(slider: boolean) {
    const open = (on: boolean) => this.vol.classList.toggle('unppt-open', on && slider);
    this.vol.addEventListener('pointerenter', (e) => {
      this.volJustOpened = slider && e.pointerType !== 'mouse' && !this.vol.classList.contains('unppt-open');
      open(true);
    });
    // 触屏上手指抬起也算"移开"：滑块留着，跟控制条一起隐藏
    this.vol.addEventListener('pointerleave', (e) => { if (e.pointerType === 'mouse') open(false); });
    this.volBtn.addEventListener('click', () => {
      const m = this.media, opened = this.volJustOpened;
      this.volJustOpened = false;
      // 声音被浏览器拦截时，这一下点击已经让它恢复出声了：不再切换静音
      if (!m || opened || justUnblocked()) return;
      if (mutedOf(m) || volumeOf(m) === 0) {
        // 音量拖到 0 以后点喇叭：恢复到一半
        if (volumeOf(m) === 0) setVolume(m, 0.5);
        setMuted(m, false);
      } else setMuted(m, true);
      this.refresh();
    });
    this.volRange.addEventListener('input', () => {
      const m = this.media;
      if (!m) return;
      const v = Number(this.volRange.value) / 100;
      setVolume(m, v);
      // 静音时往上拖就恢复出声
      if (v > 0) setMuted(m, false);
      this.refresh();
    });
  }

  /** 新的一页显示出来后调用：给页面里的音视频（点击切换播放的那一层）绑定悬停 */
  attach(page: Element) {
    this.hide();
    for (const g of Array.from(page.querySelectorAll('[data-link="media"]'))) {
      g.addEventListener('pointerenter', (e) => this.show(g, (e as PointerEvent).pointerType !== 'mouse'));
      g.addEventListener('pointerleave', () => this.hideSoon());
    }
  }

  hide() {
    this.cancelHide();
    this.bar.classList.remove('unppt-show');
    this.vol.classList.remove('unppt-open');
    this.bind(undefined);
  }

  /** touch：触屏、触控笔没有"移开"，几秒后自动隐藏 */
  private show(target: Element, touch: boolean) {
    const m = target.querySelector('video,audio') as HTMLMediaElement | null;
    if (!m) return;
    this.cancelHide();
    this.bind(m);
    const rr = this.root.getBoundingClientRect();
    const { left, top, width } = barBox(target.getBoundingClientRect(), rr);
    Object.assign(this.bar.style, { left: `${left}px`, top: `${top}px`, width: `${width}px` });
    // 音量滑块弹在喇叭按钮正上方；上方放不下、下方放得下时弹在下方
    this.vol.classList.toggle('unppt-down', top < POP_H && top + 30 + POP_H <= rr.height);
    this.bar.classList.add('unppt-show');
    this.refresh();
    if (touch) this.hideSoon(3000);
  }

  private bind(m: HTMLMediaElement | undefined) {
    if (this.media === m) return;
    for (const ev of ['timeupdate', 'play', 'pause', 'durationchange', 'loadedmetadata', VOLUME_EVENT]) {
      this.media?.removeEventListener(ev, this.update);
      m?.addEventListener(ev, this.update);
    }
    this.media = m;
  }

  /** 可以拖动的范围（秒）：去掉剪裁的开头和结尾 */
  private span(m: HTMLMediaElement): [number, number] {
    const st = Number(m.dataset.trimStart) || 0, end = Number(m.dataset.trimEnd) || 0;
    const d = isFinite(m.duration) ? m.duration : 0;
    return [st, Math.max(st, d - end)];
  }

  private refresh() {
    const m = this.media;
    if (!m) return;
    const [a, b] = this.span(m);
    this.btn.textContent = m.paused ? '▶' : '❚❚';
    this.seek.value = String(b > a ? Math.round(((m.currentTime - a) / (b - a)) * 1000) : 0);
    this.time.textContent = `${fmt(m.currentTime - a)} / ${fmt(b - a)}`;
    const silent = mutedOf(m) || blockedOf(m) || volumeOf(m) === 0;
    this.volBtn.classList.toggle('unppt-muted', silent);
    this.volBtn.setAttribute('aria-label', silent ? '取消静音' : '静音');
    this.volRange.value = String(silent ? 0 : Math.round(volumeOf(m) * 100));
  }

  private hideSoon(ms = 1200) {
    this.cancelHide();
    this.hideTimer = setTimeout(() => this.hide(), ms);
  }

  private cancelHide() {
    if (this.hideTimer !== undefined) clearTimeout(this.hideTimer);
    this.hideTimer = undefined;
  }

  destroy() {
    this.hide();
    this.bar.remove();
  }
}
