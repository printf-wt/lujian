async () => {
  // 录制用：按标题依次平滑滚动。window.__TOUR = [[选择器文本片段, 停留ms], ...]，首项 'top' 表示先跳到顶部
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const sc = [...document.querySelectorAll('*')].filter(e => e.scrollHeight > e.clientHeight + 50 && /auto|scroll/.test(getComputedStyle(e).overflowY)).sort((a, b) => b.scrollHeight - a.scrollHeight)[0];
  const heads = () => [...sc.querySelectorAll('h1,h2,h3,h4,strong,p,div')];
  const find = txt => { const hs = [...sc.querySelectorAll('h2,h3')].filter(e => e.textContent.includes(txt)); if (hs.length) return hs[hs.length - 1];
    const ps = [...sc.querySelectorAll('p,strong,span,div')].filter(e => e.children.length === 0 && e.textContent.includes(txt)); return ps[ps.length - 1]; };
  const go = async (target, speed, hold) => {
    target = Math.max(0, Math.min(target, sc.scrollHeight - sc.clientHeight));
    const start = sc.scrollTop, dist = target - start, dur = Math.max(500, Math.abs(dist) / speed * 1000), t0 = performance.now();
    while (true) { const t = Math.min(1, (performance.now() - t0) / dur); const e = t < .5 ? 2*t*t : 1 - Math.pow(-2*t+2, 2)/2; sc.scrollTop = start + dist*e; if (t >= 1) break; await sleep(16); }
    await sleep(hold);
  };
  const log = [];
  for (const [txt, hold, speed, offset] of window.__TOUR) {
    if (txt === 'top') { await go(0, 99999, hold); log.push('top'); continue; }
    if (txt === 'bottom') { await go(sc.scrollHeight, speed || 350, hold); log.push('bottom'); continue; }
    const el = find(txt); if (!el) { log.push(txt + ':notfound'); continue; }
    const r = el.getBoundingClientRect(), sr = sc.getBoundingClientRect();
    await go(sc.scrollTop + r.top - sr.top - (offset ?? 70), speed || 350, hold); log.push(txt);
  }
  return log.join(' | ');
}
