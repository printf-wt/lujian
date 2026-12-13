async () => {
  // 在已发布的网页应用里：清空会话 -> 发送 window.__MSG -> 等待回答结束 -> 返回摘要
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const msg = window.__MSG;
  // 清空会话（右上角扫帚图标）
  const broom = [...document.querySelectorAll('svg, img, i, span, div')].find(e => {
    const r = e.getBoundingClientRect(); return r.top < 140 && r.left > innerWidth - 120 && r.width > 10 && r.width < 50;
  });
  if (broom) { broom.dispatchEvent(new MouseEvent('click', {bubbles: true})); await sleep(1500);
    const ok = [...document.querySelectorAll('button')].find(b => /确定|确认|清空/.test(b.textContent.trim()) && b.offsetParent); if (ok) { ok.click(); await sleep(1500); } }
  const ta = [...document.querySelectorAll('textarea')].find(e => e.offsetParent);
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(ta), 'value').set;
  setter.call(ta, msg); ta.dispatchEvent(new Event('input', {bubbles: true}));
  await sleep(300);
  ta.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true}));
  const t0 = Date.now();
  const body = () => document.body.innerText;
  let last = '', stable = 0;
  for (let k = 0; k < 75; k++) {
    await sleep(2000);
    const b = body();
    const started = b.lastIndexOf(msg.slice(0, 12)) >= 0;
    if (started && b === last) { stable++; } else { stable = 0; }
    last = b;
    const tail = b.slice(b.lastIndexOf(msg.slice(0, 12)));
    const busy = /停止回答|正在识别|深度思考中/.test(tail);
    if (started && !busy && stable >= 2 && tail.length > msg.length + 30) break;
  }
  const b = body();
  const tail = b.slice(b.lastIndexOf(msg.slice(0, 12)) + msg.length);
  const m = tail.match(/分类：\s*(我方责任|对方责任|责任争议)/);
  const cite = tail.match(/引用\s*(\d+)\s*条，核实\s*(\d+)\s*条/);
  return JSON.stringify({
    secs: Math.round((Date.now() - t0) / 1000),
    sent: b.includes(msg.slice(0, 12)),
    type: m ? m[1] : null,
    cite: cite ? [Number(cite[1]), Number(cite[2])] : null,
    safety_first: /先确保安全/.test(tail.slice(0, 200)),
    asked: /还需要确认/.test(tail),
    head: tail.slice(0, 300).replace(/\s+/g, ' '),
    full: tail.slice(0, 12000),
    laws: [...new Set((tail.match(/(实施条例|道交法|安全法|程序规定)[^，。；\s]{0,4}第[一二三四五六七八九十百〇零]+条/g) || []))].slice(0, 8)
  });
}
