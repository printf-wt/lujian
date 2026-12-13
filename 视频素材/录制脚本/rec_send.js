async () => {
  // 录制用：可选清空会话 -> 逐字输入 window.__MSG -> 回车 -> 等回答结束
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const msg = window.__MSG;
  if (window.__CLEAR) {
    const broom = [...document.querySelectorAll('svg, img, i, span, div')].find(e => {
      const r = e.getBoundingClientRect(); return r.top < 140 && r.left > innerWidth - 120 && r.width > 10 && r.width < 50;
    });
    if (broom) { broom.dispatchEvent(new MouseEvent('click', {bubbles: true})); await sleep(1200);
      const ok = [...document.querySelectorAll('button')].find(b => /确定|确认|清空/.test(b.textContent.trim()) && b.offsetParent); if (ok) { ok.click(); await sleep(1500); } }
  }
  const ta = [...document.querySelectorAll('textarea')].find(e => e.offsetParent);
  ta.focus();
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(ta), 'value').set;
  let v = '';
  for (const ch of msg) { v += ch; setter.call(ta, v); ta.dispatchEvent(new Event('input', {bubbles: true})); await sleep(90); }
  await sleep(700);
  ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true}));
  const t0 = Date.now();
  window.__SENT_AT = t0;
  let last = '', stable = 0;
  for (let k = 0; k < 90; k++) {
    await sleep(1000);
    const b = document.body.innerText;
    const i = b.lastIndexOf(msg.slice(0, 12));
    const started = i >= 0;
    if (started && b === last) stable++; else stable = 0;
    last = b;
    const tail = b.slice(i);
    const busy = /停止回答|正在识别|深度思考中/.test(tail);
    if (started && !busy && stable >= 3 && tail.length > msg.length + 30) break;
  }
  const b = document.body.innerText;
  const tail = b.slice(b.lastIndexOf(msg.slice(0, 12)) + msg.length);
  return JSON.stringify({secs: Math.round((Date.now() - t0) / 1000), head: tail.slice(0, 300), len: tail.length});
}
