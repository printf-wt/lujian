async () => {
  // 录制用：直接动画工作流画布的视口变换，按 window.__SHOTS 依次移动“镜头”
  // __SHOTS = [[x0, y0, x1, y1, 移动ms, 停留ms], ...]（画布坐标）
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const vp = document.querySelector('.x6-graph-svg-viewport');
  const box = document.querySelector('.x6-graph').getBoundingClientRect();
  const cur = () => { const m = vp.getAttribute('transform').match(/matrix\(([^)]+)\)/)[1].split(',').map(Number); return {s: m[0], tx: m[4], ty: m[5]}; };
  const fit = ([x0, y0, x1, y1]) => { const pad = 40; const s = Math.min((box.width - 2 * pad) / (x1 - x0), (box.height - 2 * pad - 90) / (y1 - y0));
    return {s, tx: (box.width - s * (x1 - x0)) / 2 - s * x0, ty: (box.height - 90 - s * (y1 - y0)) / 2 - s * y0}; };
  const set = v => vp.setAttribute('transform', `matrix(${v.s},0,0,${v.s},${v.tx},${v.ty})`);
  for (const sh of window.__SHOTS) {
    const a = cur(), b = fit(sh.slice(0, 4)), dur = sh[4], t0 = performance.now();
    // 在“画面中心 + 缩放”空间里插值，镜头移动更自然
    const cx = v => (box.width / 2 - v.tx) / v.s, cy = v => ((box.height - 90) / 2 - v.ty) / v.s;
    const A = {cx: cx(a), cy: cy(a), ls: Math.log(a.s)}, B = {cx: cx(b), cy: cy(b), ls: Math.log(b.s)};
    while (dur > 0) {
      const t = Math.min(1, (performance.now() - t0) / dur), e = t < .5 ? 4*t*t*t : 1 - Math.pow(-2*t + 2, 3) / 2;
      const s = Math.exp(A.ls + (B.ls - A.ls) * e), X = A.cx + (B.cx - A.cx) * e, Y = A.cy + (B.cy - A.cy) * e;
      set({s, tx: box.width / 2 - s * X, ty: (box.height - 90) / 2 - s * Y});
      if (t >= 1) break; await sleep(16);
    }
    if (dur === 0) set(b);
    await sleep(sh[5]);
  }
  return cur();
}
