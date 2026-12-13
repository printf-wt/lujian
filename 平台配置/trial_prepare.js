async () => {
  // 在工作流画布的“试运行”面板中准备一条测试消息（消息放在 window.__MSG），随后由调用方按 Enter 发送
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const findTa = () => [...document.querySelectorAll('textarea,input')].find(e => (e.placeholder || '').includes('请输入问题') && e.offsetParent);
  let ta = findTa();
  if (!ta) {
    const b = [...document.querySelectorAll('*')].find(e => e.childElementCount === 0 && e.textContent.trim() === '试运行');
    b.click(); await sleep(2500); ta = findTa();
  }
  if (!ta) return 'no input';
  // 清空会话（面板右上角的垃圾桶图标）
  const trash = [...document.querySelectorAll('*')].filter(e => e.offsetParent && /delete|clean|clear|trash/i.test(e.className && e.className.baseVal !== undefined ? e.className.baseVal : (e.className || '')))
    .find(e => { const r = e.getBoundingClientRect(); return r.top < 200 && r.left > innerWidth * 0.7; });
  if (trash) { trash.click(); await sleep(1500); ta = findTa(); }
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(ta), 'value').set;
  setter.call(ta, window.__MSG);
  ta.dispatchEvent(new Event('input', {bubbles: true}));
  ta.focus();
  window.__t0 = Date.now();
  return 'ready' + (trash ? ' (cleared)' : '');
}
