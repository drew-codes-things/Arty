IN_THE_PAGE = r"""(() => {
  const MOST_ELEMENTS = 4000, MOST_SHOWN = 6, MOST_LISTED = 300, MOST_CLASHES = 60, SMALLEST_TAP = 24;
  const PRESSED = 'a,button,input,select,textarea,summary,[onclick],[role=button],[role=link],[role=tab],[role=menuitem],[role=switch],[role=checkbox]';
  const attribute = (element, name) => Element.prototype.getAttribute.call(element, name);
  const tidy = text => String(text || '').trim().replace(/\s+/g, ' ');
  const pathOf = element => {
    const parts = [];
    for (let node = element; node && node !== document.documentElement; node = node.parentElement)
      parts.unshift(node.localName.replace(/[^\w-]/g, '\\$&') + ':nth-child(' + (Array.prototype.indexOf.call(node.parentElement.children, node) + 1) + ')');
    return ['html', ...parts].join('>');
  };
  const isShown = element => {
    const box = element.getBoundingClientRect();
    return box.width >= 1 && box.height >= 1 && box.right > 0 && box.bottom + scrollY > 0
      && element.checkVisibility({opacityProperty: true, visibilityProperty: true});
  };
  const labelsOf = element => Array.from(element.labels || []).map(label => label.innerText).join(' ');
  const pictureNames = element => Array.from(element.querySelectorAll('img,svg')).map(picture => attribute(picture, 'alt') || attribute(picture, 'aria-label')
    || (picture.querySelector('title') || {}).textContent || '').join(' ');
  const describedBy = element => (attribute(element, 'aria-labelledby') || '').split(/\s+/).map(id => (document.getElementById(id) || {}).innerText || '').join(' ');
  const isTyped = element => element.matches('textarea,select') || element.matches('input') && !/^(button|submit|reset|image)$/.test(element.type);
  const nameOf = element => tidy(attribute(element, 'aria-label')) || tidy(describedBy(element)) || tidy(labelsOf(element))
    || (isTyped(element) ? '' : tidy(element.innerText) || tidy(element.value)) || tidy(pictureNames(element))
    || tidy(attribute(element, 'title')) || tidy(attribute(element, 'placeholder')) || tidy(attribute(element, 'name'));
  const hintsOf = element => [nameOf(element), labelsOf(element), isTyped(element) ? '' : element.innerText, isTyped(element) ? '' : element.value,
    pictureNames(element), ...['aria-label', 'title', 'name', 'id', 'placeholder', 'onclick', 'data-action', 'formaction'].map(name => attribute(element, name))]
    .map(tidy).join(' ').slice(0, 1000);
  const nextOption = element => element.localName === 'select' && element.options.length > 1
    ? (element.selectedIndex + 1) % element.options.length : -1;
  const isPressable = element => {
    if (element.matches(PRESSED)) return true;
    if (element.localName === 'label' || element.closest('label')) return false;
    return getComputedStyle(element).cursor === 'pointer' && getComputedStyle(element.parentElement).cursor !== 'pointer';
  };
  const describe = element => {
    const form = element.form || null, option = nextOption(element);
    return {path: pathOf(element), name: nameOf(element).slice(0, 60), hints: hintsOf(element), tag: element.localName, type: String(element.type || ''),
      raw: tidy(attribute(element, 'href')), href: element.localName === 'a' && typeof element.href === 'string' ? element.href : '',
      shown: isShown(element), disabled: !!element.disabled || !!element.readOnly || attribute(element, 'aria-disabled') === 'true',
      download: element.hasAttribute('download'), autocomplete: tidy(attribute(element, 'autocomplete')),
      submits: !!form && /^(submit|image)$/.test(element.type), chosen: ['aria-selected', 'aria-pressed', 'aria-checked'].some(name => attribute(element, name) === 'true')
        || !!attribute(element, 'aria-current') && attribute(element, 'aria-current') !== 'false' || element.type === 'radio' && element.checked,
      option, optionName: option < 0 ? '' : tidy(element.options[option].text)};
  };
  const find = path => { try { return document.querySelector(path); } catch (error) { return null; } };
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1;
  const pen = canvas.getContext('2d', {willReadFrequently: true}), colours = new Map();
  const colourOf = text => {
    if (!colours.has(text)) {
      pen.clearRect(0, 0, 1, 1);
      pen.fillStyle = '#000';
      pen.fillStyle = text;
      pen.fillRect(0, 0, 1, 1);
      const [red, green, blue, alpha] = pen.getImageData(0, 0, 1, 1).data;
      colours.set(text, [red, green, blue, alpha / 255]);
    }
    return colours.get(text);
  };
  const over = (top, under) => [0, 1, 2].map(i => top[i] * top[3] + under[i] * (1 - top[3]));
  const lightness = rgb => {
    const [red, green, blue] = rgb.map(part => part / 255).map(part => part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4);
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
  };
  const backgroundOf = element => {
    const layers = [];
    for (let node = element; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.backgroundImage !== 'none') return null;
      const paint = colourOf(style.backgroundColor);
      if (paint[3] > 0) layers.push(paint);
      if (paint[3] === 1) break;
    }
    return layers.reduceRight((under, layer) => over(layer, under), [255, 255, 255]);
  };
  const opacityOf = element => {
    let seen = 1;
    for (let node = element; node; node = node.parentElement) seen *= Number(getComputedStyle(node).opacity);
    return seen;
  };
  const clipped = (element, boxes) => {
    let seen = boxes.map(({left, top, right, bottom}) => ({left, top, right, bottom}));
    for (let node = element; node && node !== document.body; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.overflowX === 'visible' && style.overflowY === 'visible') continue;
      const frame = node.getBoundingClientRect();
      seen = seen.map(box => ({left: Math.max(box.left, frame.left), top: Math.max(box.top, frame.top),
        right: Math.min(box.right, frame.right), bottom: Math.min(box.bottom, frame.bottom)}));
    }
    return seen.map(box => ({...box, width: box.right - box.left, height: box.bottom - box.top})).filter(box => box.width > 1 && box.height > 1);
  };
  const textsOf = elements => {
    const texts = [], range = document.createRange();
    for (const element of elements) {
      const own = Array.from(element.childNodes).filter(node => node.nodeType === 3 && node.textContent.trim());
      if (!own.length || element.matches('script,style,noscript,template,option,title')) continue;
      const boxes = own.flatMap(node => { range.selectNodeContents(node); return Array.from(range.getClientRects()); })
        .filter(box => box.width > 1 && box.height > 1);
      const seen = clipped(element, boxes);
      if (seen.length) texts.push({element, boxes, seen});
    }
    return texts;
  };
  const inside = (box, x, y) => box.left <= x && x <= box.right && box.top <= y && y <= box.bottom;
  const contrastOf = (texts, all) => {
    const found = {checked: 0, failed: [], skipped: 0};
    const laid = all.filter(element => element.matches('img,video,canvas,svg,picture') || getComputedStyle(element).position !== 'static'
      && (getComputedStyle(element).backgroundImage !== 'none' || colourOf(getComputedStyle(element).backgroundColor)[3] > 0));
    for (const {element, boxes} of texts) {
      const style = getComputedStyle(element), back = backgroundOf(element);
      if (!back || style.backgroundClip === 'text') { found.skipped += 1; continue; }
      const own = colourOf(style.color);
      const ink = over([own[0], own[1], own[2], own[3] * opacityOf(element)], back);
      const [high, low] = [lightness(ink), lightness(back)].sort((a, b) => b - a);
      const size = parseFloat(style.fontSize), ratio = (high + 0.05) / (low + 0.05);
      const needed = size >= 24 || size >= 18.6 && Number(style.fontWeight) >= 700 ? 3 : 4.5;
      if (ratio < needed) {
        const [x, y] = [boxes[0].left + boxes[0].width / 2, boxes[0].top + boxes[0].height / 2];
        if (laid.some(other => !other.contains(element) && !element.contains(other) && inside(other.getBoundingClientRect(), x, y))) { found.skipped += 1; continue; }
        found.failed.push({name: nameOf(element), why: ratio.toFixed(1) + ' to 1, needs ' + needed});
      }
      found.checked += 1;
    }
    return found;
  };
  const cutOff = (texts, width) => {
    const failed = [];
    for (const {element, boxes} of texts) {
      let why = '', scrolls = false;
      for (let node = element; node && node !== document.body && !why; node = node.parentElement) {
        const style = getComputedStyle(node), frame = node.getBoundingClientRect();
        if (/auto|scroll/.test(style.overflowX + style.overflowY)) { scrolls = true; break; }
        if (frame.width <= 2 || frame.height <= 2) break;
        const crosses = (from, to, start, end) => Math.min(to, end) - Math.max(from, start) > 2 && (to > end + 2 || from < start - 2);
        if (/hidden|clip/.test(style.overflowX) && boxes.some(box => crosses(box.left, box.right, frame.left, frame.right) && box.bottom > frame.top && box.top < frame.bottom)
          || /hidden|clip/.test(style.overflowY) && boxes.some(box => crosses(box.top, box.bottom, frame.top, frame.bottom) && (Math.min(box.bottom, frame.bottom) - Math.max(box.top, frame.top)) < 0.8 * box.height))
          why = 'its box is too small for it';
      }
      if (!why && !scrolls && boxes.some(box => box.left < width && box.right > width + 1)) why = 'it runs off the side of the screen';
      if (why) failed.push({name: nameOf(element), why});
    }
    return {checked: texts.length, failed, skipped: 0};
  };
  const overlaps = texts => {
    const lines = texts.flatMap(({element, seen}) => seen.map(box => ({element, box}))).sort((a, b) => a.box.top - b.box.top);
    const failed = [], met = new Set();
    let above = [];
    for (const line of lines) {
      if (failed.length >= MOST_CLASHES) break;
      above = above.filter(other => other.box.bottom > line.box.top);
      for (const other of above) {
        if (met.has(line.element) || other.element.contains(line.element) || line.element.contains(other.element)) continue;
        const wide = Math.min(other.box.right, line.box.right) - Math.max(other.box.left, line.box.left);
        const tall = Math.min(other.box.bottom, line.box.bottom) - Math.max(other.box.top, line.box.top);
        if (wide <= 0 || tall <= 0 || wide * tall <= 0.25 * Math.min(other.box.width * other.box.height, line.box.width * line.box.height)) continue;
        met.add(line.element);
        failed.push({name: nameOf(line.element), why: 'it lies over "' + nameOf(other.element).slice(0, 40) + '"'});
      }
      above.push(line);
    }
    return {checked: texts.length, failed, skipped: 0};
  };
  const tapSizes = (all, isPhone) => {
    const tapped = isPhone ? all.filter(element => element.matches('a[href],button,input,select,[onclick],[role=button]')
      && !(element.localName === 'a' && element.closest('p,li')) && !element.closest('label')) : [];
    const failed = tapped.map(element => ({element, box: element.getBoundingClientRect()}))
      .filter(({box}) => box.width < SMALLEST_TAP || box.height < SMALLEST_TAP)
      .map(({element, box}) => ({name: nameOf(element), why: Math.round(box.width) + ' by ' + Math.round(box.height) + ' pixels, needs ' + SMALLEST_TAP + ' by ' + SMALLEST_TAP}));
    return {checked: tapped.length, failed, skipped: 0};
  };
  const pictures = (all, isWrong, why) => {
    const images = all.filter(element => element.localName === 'img');
    const failed = images.filter(isWrong).map(image => ({name: tidy(attribute(image, 'alt')) || tidy(attribute(image, 'src')).slice(0, 60), why}));
    return {checked: images.length, failed, skipped: 0};
  };
  const measureLooks = (width, isPhone) => {
    const everything = Array.from(document.body.querySelectorAll('*'));
    const all = [document.body, ...everything.slice(0, MOST_ELEMENTS)].filter(isShown), texts = textsOf(all);
    const tooWide = isPhone ? Math.max(document.documentElement.scrollWidth, innerWidth) - width
      : document.documentElement.scrollWidth - document.documentElement.clientWidth;
    const found = {contrast: contrastOf(texts, all), 'cut off': cutOff(texts, width), overlap: overlaps(texts), 'tap size': tapSizes(all, isPhone),
      'sideways scrolling': {checked: 1, failed: tooWide > 1 ? [{name: 'the page', why: tooWide + ' pixels wider than the screen'}] : [], skipped: 0},
      'missing alt text': pictures(all, image => attribute(image, 'alt') === null && !image.closest('[aria-hidden=true],[role=presentation]'), 'no alt text'),
      'pictures that did not load': pictures(Array.from(document.images), image => image.complete && !image.naturalWidth && !!attribute(image, 'src'), 'it did not load')};
    for (const check of Object.values(found)) Object.assign(check, {count: check.failed.length, failed: check.failed.slice(0, MOST_SHOWN)});
    return {checks: found, texts: texts.length, leftOut: Math.max(0, everything.length - MOST_ELEMENTS)};
  };
  const controls = () => {
    const found = Array.from(document.body.querySelectorAll('*')).slice(0, MOST_ELEMENTS)
      .filter(element => element.type !== 'hidden' && isPressable(element) && !element.parentElement.closest('a,button,summary'));
    return {listed: found.slice(0, MOST_LISTED).map(describe), leftOut: Math.max(0, found.length - MOST_LISTED)};
  };
  const pointOf = path => {
    const element = find(path);
    if (!element || !isShown(element)) return null;
    element.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
    for (const box of element.getClientRects()) {
      const [x, y] = [box.left + box.width / 2, box.top + box.height / 2], top = document.elementFromPoint(x, y);
      if (top && (top === element || element.contains(top) && top.closest(PRESSED) === element.closest(PRESSED))) return [x, y];
    }
    return null;
  };
  const watched = {moves: new Map(), changed: false, calm: true, submitted: false};
  const observer = new MutationObserver(list => {
    for (const change of list) {
      const what = change.type + ' ' + (change.attributeName || '');
      if (!watched.moves.has(change.target)) watched.moves.set(change.target, new Set());
      const known = watched.moves.get(change.target);
      if (watched.calm) known.add(what);
      else if (!known.has(what)) watched.changed = true;
      else watched.moved = true;
    }
  });
  observer.observe(document.documentElement, {subtree: true, childList: true, attributes: true, characterData: true});
  addEventListener('submit', event => { watched.submitted = true; event.preventDefault(); event.stopImmediatePropagation(); }, true);
  const stateNow = () => JSON.stringify([location.href, document.title, Math.round(scrollX), Math.round(scrollY),
    Array.from(document.querySelectorAll('details,dialog')).map(element => element.open), Array.from(document.querySelectorAll('video,audio')).map(player => player.paused),
    Array.from(document.querySelectorAll('input,select,textarea')).map(field => [field.value, field.checked])]);
  const getReady = () => {
    for (const element of document.querySelectorAll('[target],[formtarget]')) ['target', 'formtarget'].forEach(name => element.removeAttribute(name));
    observer.takeRecords();
    Object.assign(watched, {calm: false, changed: false, moved: false, submitted: false, state: stateNow()});
  };
  const reaction = () => ({changed: watched.changed || stateNow() !== watched.state, moved: !!watched.moved, submitted: watched.submitted});
  const choose = path => {
    const element = find(path), option = nextOption(element);
    element.selectedIndex = option;
    for (const kind of ['input', 'change']) element.dispatchEvent(new Event(kind, {bubbles: true}));
    return element.selectedIndex === option;
  };
  const holds = path => { const element = find(path); return element ? {value: String(element.value || ''), checked: !!element.checked} : null; };
  const formChecks = () => Array.from(document.querySelectorAll('form')).slice(0, 10).map(form => {
    const fields = Array.from(form.querySelectorAll('input,select,textarea')).filter(field => field.willValidate && isShown(field) && !/^(submit|button|image|reset)$/.test(field.type));
    const refuses = (field, value) => {
      const before = field.value;
      field.value = value;
      const refused = !field.validity.valid;
      field.value = before;
      return refused;
    };
    const written = fields.filter(field => !/^(checkbox|radio|file|range|color)$/.test(field.type));
    return {name: tidy(attribute(form, 'aria-label') || attribute(form, 'name') || attribute(form, 'id')).slice(0, 60), fields: fields.length, own: form.hasAttribute('novalidate'),
      needed: fields.filter(field => field.required).length, refusesEmpty: written.some(field => field.required && refuses(field, '')) || fields.some(field => !written.includes(field) && field.required && !field.validity.valid),
      addresses: written.filter(field => field.type === 'email').length, refusesWrong: written.filter(field => field.type === 'email').every(field => refuses(field, 'not an address'))};
  });
  globalThis.arty = {measureLooks, controls, describe: path => { const element = find(path); return element ? describe(element) : null; }, pointOf, getReady, reaction, choose, holds, formChecks,
    hasTarget: name => name === '' || name === 'top' || !!document.getElementById(name) || !!document.getElementsByName(name)[0]};
  return true;
})()"""

WITHOUT_CALLS = "for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection']) delete window[name];"
BEFORE_THE_PAGE = r"""(() => {
  const tell = globalThis.artyNoted;
  delete globalThis.artyNoted;
  const note = what => { try { tell(what); } catch (error) { return; } };
  window.open = () => { note('window'); return {closed: false, opener: null, location: {}, focus() {}, blur() {}, close() {}, postMessage() {}}; };
  window.print = () => note('print');
  window.WebSocket = class extends EventTarget {
    constructor(address) { super(); note('stopped'); Object.assign(this, {url: String(address), readyState: 0, bufferedAmount: 0, protocol: '', extensions: ''}); }
    send() { throw new DOMException('Still in CONNECTING state.', 'InvalidStateError'); }
    close() { this.readyState = 3; }
  };
  Object.assign(window.WebSocket, {CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3});
  for (const name of ['WebTransport', 'RTCPeerConnection', 'webkitRTCPeerConnection'])
    if (name in window) window[name] = class { constructor() { note('stopped'); throw new DOMException(name + ' is not available', 'NotSupportedError'); } };
})()"""
