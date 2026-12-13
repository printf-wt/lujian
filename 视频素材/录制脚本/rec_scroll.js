async () => {
  // 录制用：在聊天区域平滑滚动。window.__SCROLL = {to: 'top'|'bottom'|文本, px_per_sec}
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const els = [...document.querySelectorAll('*')].filter(e => e.scrollHeight > e.clientHeight + 50 && /auto|scroll/.test(getComputedStyle(e).overflowY));
  els.sort((a, b) => b.scrollHeight - a.scrollHeight);
  const sc = els[0];
  const o = window.__SCROLL || {};
  let target;
  if (o.to === 'top') target = 0;
  else if (o.to === 'bottom' || !o.to) target = sc.scrollHeight - sc.clientHeight;
  else {
    const w = document.createTreeWalker(sc, NodeFilter.SHOW_TEXT);
    let n, hit = null; const all = [];
    while ((n = w.nextNode())) if (n.textContent.includes(o.to)) all.push(n);
    hit = o.last ? all[all.length - 1] : all[0];
    if (!hit) return 'notfound';
    const r = hit.parentElement.getBoundingClientRect(), sr = sc.getBoundingClientRect();
    target = sc.scrollTop + r.top - sr.top - (o.offset ?? 80);
  }
  target = Math.max(0, Math.min(target, sc.scrollHeight - sc.clientHeight));
  const start = sc.scrollTop, dist = target - start, speed = o.px_per_sec || 300;
  const dur = Math.max(400, Math.abs(dist) / speed * 1000), t0 = performance.now();
  while (true) {
    const t = Math.min(1, (performance.now() - t0) / dur);
    const e = t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
    sc.scrollTop = start + dist * e;
    if (t >= 1) break;
    await sleep(16);
  }
  await sleep(o.hold || 1500);
  return JSON.stringify({from: start, to: target, max: sc.scrollHeight - sc.clientHeight, cls: sc.className.slice(0, 60)});
}
