'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createWorld, settleAll } = require('./fakedom');
const { webPageUrl } = require('../page-link');

const RENDERER = path.join(__dirname, '..', 'renderer');
const TEXT_TAG = '#text';
const DRAWN_TAGS = new Set([TEXT_TAG, 'p', 'h3', 'h4', 'h5', 'h6', 'hr', 'blockquote', 'ul', 'ol', 'li', 'div', 'span', 'button', 'pre', 'code',
  'table', 'thead', 'tbody', 'tr', 'th', 'td', 'a', 'strong', 'em']);
const LINK_FIELDS = ['href', 'title', 'rel'];
const SLOWEST_READ_MS = 400;

function drawn(text, world = createWorld()) {
  world.context.written = text;
  return world.run("add('arty', written)");
}

function outline(node) {
  if (node.tag === TEXT_TAG) return node.textContent;
  const inside = node.own + node.children.map(outline).join('');
  return `<${node.tag}${node.tag === 'a' ? ` ${node.href}` : ''}>${inside}</${node.tag}>`;
}

const shape = (text) => drawn(text).children.map(outline).join('');
const chunk = (text) => ({ type: 'chunk', index: 0, reply: 'spoken words', text, speech: '', audio: null, quoted: false });

test('paragraphs keep their lines and round brackets', () => {
  assert.equal(shape('One (really)\nstill one.\n\nTwo (yes).'), '<p>One (really)\nstill one.</p><p>Two (yes).</p>');
});

test('bold and italics are drawn, sums and names with underscores are left alone', () => {
  assert.equal(shape('**bold** and *soft* and ***both*** and __strong__ and _light_'),
    '<p><strong>bold</strong> and <em>soft</em> and <strong><em>both</em></strong> and <strong>strong</strong> and <em>light</em></p>');
  assert.equal(shape('**a *b* c**'), '<p><strong>a <em>b</em> c</strong></p>');
  assert.equal(shape('12*7*2 is 168, 3 * 4 * 5 is 60, snake_case_name, 2 ** 3 ** 1'), '<p>12*7*2 is 168, 3 * 4 * 5 is 60, snake_case_name, 2 ** 3 ** 1</p>');
  assert.equal(shape('\\*not soft\\* and `*code*`'), '<p>*not soft* and <code>*code*</code></p>');
});

test('lists nest, and a numbered list goes on from its own number', () => {
  assert.equal(shape('- one\n  - inner\n- two'), '<ul><li>one<ul><li>inner</li></ul></li><li>two</li></ul>');
  const [numbered] = drawn('3. three\n4. four').children;
  assert.equal(outline(numbered), '<ol><li>three</li><li>four</li></ol>');
  assert.equal(numbered.start, 3);
  assert.equal(shape('1. one\n\n2. two\n\nafter'), '<ol><li>one</li><li>two</li></ol><p>after</p>');
  assert.equal(shape('He was born in\n1984. A good year.'), '<p>He was born in\n1984. A good year.</p>');
});

test('headings, rules and quotes', () => {
  assert.equal(shape('# Big #\ntext\n---\n> said\n> twice'), '<h3>Big</h3><p>text</p><hr></hr><blockquote><p>said\ntwice</p></blockquote>');
});

test('a table has a head, sides and the cells it was given', () => {
  const [frame] = drawn('| Train | Time |\n|:--|--:|\n| **Fast** | 9:15 |\n| a \\| b |').children;
  assert.equal(outline(frame), '<div><table><thead><tr><th>Train</th><th>Time</th></tr></thead><tbody><tr><td><strong>Fast</strong></td><td>9:15</td></tr>'
    + '<tr><td>a | b</td></tr></tbody></table></div>');
  assert.deepEqual(frame.querySelectorAll('th').map((cell) => cell.className), ['', 'right']);
});

test('a row with more cells than headings, or a table past the limits, stays text with every word', () => {
  for (const written of ['| Train | Time |\n|:--|--:|\n| Fast | 9:15 | extra |', `|${'a|'.repeat(41)}\n|${'-|'.repeat(41)}`,
    `|a|\n|-|${'\n|b|'.repeat(500)}`]) {
    const reply = drawn(written);
    assert.equal(reply.querySelectorAll('table').length, 0);
    assert.equal(reply.textContent, written);
  }
});

test('a code block keeps every character and its button copies exactly the code', async () => {
  const world = createWorld();
  const copied = [];
  world.context.navigator = { clipboard: { writeText: async (text) => { copied.push(text); } } };
  const code = 'if a < b:\n\n    print("*x*")';
  const reply = drawn(`Run:\n\`\`\`python\n${code}\n\`\`\`\nDone.`, world);
  assert.equal(reply.querySelector('pre').textContent, code);
  assert.equal(reply.querySelector('.code-head').querySelector('span').textContent, 'python');
  const button = reply.querySelector('.code-copy');
  await button.click();
  assert.deepEqual(copied, [code]);
  assert.equal(button.textContent, 'Copied');
  world.context.navigator.clipboard.writeText = async () => { throw new Error('not allowed'); };
  await button.click();
  assert.equal(button.textContent, 'Couldn’t copy');
});

test('code and tables that the keyboard can reach have a name', () => {
  const reply = drawn('```python\nx\n```\n\n```\ny\n```\n\n| A |\n|---|\n| 1 |');
  const reachable = reply.descendants().filter((node) => node.tabIndex === 0);
  assert.deepEqual(reachable.map((node) => [node.role, node.ariaLabel]), [['group', 'Code, python'], ['group', 'Code'], ['group', 'Table']]);
});

test('a link opens outside the window, and only after its address was checked', async () => {
  const world = createWorld();
  const opened = [];
  world.context.window.arty.openPage = (address) => opened.push(address);
  const reply = drawn('See [the *docs*](https://example.com/a_(b)) or https://example.org/x_y.', world);
  assert.equal(outline(reply.children[0]),
    '<p>See <a https://example.com/a_(b)>the <em>docs</em></a><span> (example.com)</span> or <a https://example.org/x_y>https://example.org/x_y</a>.</p>');
  let stayed = 0;
  for (const link of reply.querySelectorAll('a')) for (const handler of link.listeners.click) handler({ preventDefault() { stayed += 1; } });
  assert.deepEqual(opened, ['https://example.com/a_(b)', 'https://example.org/x_y']);
  assert.equal(stayed, 2);
});

test('a link whose words name another site says where it goes', () => {
  for (const words of ['https://bank.example/login', 'bank.example', 'go to **bank.example** now', 'bank\u200b.example', 'bank\\.example', 'ｂank.example']) {
    assert.match(drawn(`[${words}](https://evil.example/x)`).textContent, / \(evil\.example\)$/, words);
  }
  assert.equal(drawn('[www.bank.example](https://bank.example/x)').textContent, 'www.bank.example (bank.example)');
  assert.equal(drawn('[the bank](https://bank.example/x)').textContent, 'the bank (bank.example)');
});

const EVIL = 'https://evil.example/x';
const LONGEST_LINK_WORDS = 121;
const UNSEEN = [' ', '\t', '\u00a0', '\u00ad', '\u034f', '\u061c', '\u115f', '\u17b4', '\u180e', '\u2003', '\u200b', '\u200d', '\u200e', '\u202e', '\u2060', '\u2066', '\u2800', '\u3000', '\u3164', '\ufe0f', '\ufeff', '\uffa0', '\u{e0041}'];
const LYING_WORDS = [
  `${' '.repeat(201)}paypal.com`, `${'\u3164'.repeat(201)}paypal.com`, `${'x'.repeat(201)}paypal.com`, 'paypal.com', 'www.paypal.com', 'PayPal.com', 'paypal.com/login',
  'https://paypal.com', 'https://paypal.com/', 'http://evil.example/x', 'https://evil.example/', 'https://evil.example/y', 'evil.example', 'evil.example/x',
  ...UNSEEN.map((unseen) => `pay${unseen}pal.com`), `${EVIL}\u200b`, `\u00ad${EVIL}`, ` ${EVIL}`,
  '192.0.2.7', '3221225991', '0xC0000207', '::1', '2001:db8::1', 'localhost', 'paypal', 'paypal .com', 'paypal\u2024com', 'paypal\u3002com', 'paypal\uff0ecom', 'paypal\u2215com',
  '\u0440\u0430ypal.com', '\u0440\u0430\u0443\u0440\u0430l.com', 'p\u0430ypal', 'ｐaypal.com', '𝗽𝗮𝘆𝗽𝗮𝗹.com', 'xn--ypal-43d9g.com', 'moc.lapyap\u202e', '\u202elapyap',
  '**paypal**.com', '*paypal.com*', '`paypal.com`', 'pay**pal.c**om', 'paypal\\.com', '~~evil.example~~ paypal.com', 'paypal.com (paypal.com)', 'click here', 'me@paypal.com', 'mailto:me@paypal.com',
];

function hostBeside(reply) {
  const link = reply.querySelector('a');
  return link.nextElementSibling?.className === 'link-host' ? link.nextElementSibling.textContent : null;
}

test('every link whose words are not its address has its real host beside it', () => {
  const world = createWorld();
  assert.ok(LYING_WORDS.length >= 60);
  for (const words of LYING_WORDS) {
    const reply = drawn(`[${words}](${EVIL}) and more`, world);
    assert.equal(hostBeside(reply), ' (evil.example)', JSON.stringify(words));
    assert.ok(Array.from(reply.querySelector('a').textContent).length <= LONGEST_LINK_WORDS, JSON.stringify(words));
  }
});

test('the host is written in plain letters, whole, and with its port', () => {
  const longHost = `${'a'.repeat(60)}.${'b'.repeat(60)}.${'c'.repeat(60)}.example`;
  for (const [target, host] of [
    ['https://\u0440\u0430ypal.com/', 'xn--ypal-43d9g.com'], ['https://b\u00fccher.example/x', 'xn--bcher-kva.example'], ['https://ｅvil.example/x', 'evil.example'],
    ['https://pay\u00adpal.example/x', 'paypal.example'], ['https://%65vil.example/x', 'evil.example'], ['http://3221225991/x', '192.0.2.7'], ['http://0xC0000207/x', '192.0.2.7'],
    ['https://evil.example:8443/x', 'evil.example:8443'], ['https://paypal.com.evil.example/x', 'paypal.com.evil.example'], [`https://${longHost}/`, longHost],
  ]) {
    assert.equal(hostBeside(drawn(`[${'long '.repeat(80)}](${target})`)), ` (${host})`, target);
  }
  assert.equal(hostBeside(drawn('Go to https://\u0440\u0430ypal.com/ now')), ' (xn--ypal-43d9g.com)');
});

test('characters nobody can see stay in the words that are shown', () => {
  for (const words of ['the fam\u00adily \u{1f468}\u200d\u{1f469}\u200d\u{1f467}', '\u200eright\u200b here', 'pay\u200bpal.com']) {
    assert.equal(drawn(words).textContent, words, JSON.stringify(words));
    assert.equal(drawn(`[${words}](${EVIL})`).querySelector('a').textContent, words, JSON.stringify(words));
  }
});

test('words nobody can see are replaced by the host', () => {
  const world = createWorld();
  for (const unseen of ['', ...UNSEEN, UNSEEN.join('')]) {
    const reply = drawn(`[${unseen}](${EVIL})`, world);
    assert.equal(reply.textContent, 'evil.example', JSON.stringify(unseen));
  }
});

test('a link that shows exactly its address says it once', () => {
  for (const text of [EVIL, `[${EVIL}](${EVIL})`, 'https://evil.example', 'https://evil.example/_a_']) {
    assert.equal(hostBeside(drawn(text)), null, text);
  }
});

test('in presentation mode no address is in a tooltip or beside a link', () => {
  const world = createWorld({ storage: { presenting: 'true' } });
  const reply = drawn(`[the bank](${EVIL}) and [ ](${EVIL})`, world);
  assert.deepEqual(reply.querySelectorAll('a').map((link) => link.title), ['', '']);
  assert.deepEqual(reply.querySelectorAll('a').map((link) => link.textContent), ['the bank', 'link']);
  const styles = fs.readFileSync(path.join(RENDERER, 'style.css'), 'utf8');
  assert.match(styles, /\.presenting \.link-host \{ display: none; \}/);
  assert.equal(drawn(`[the bank](${EVIL})`).querySelector('a').title, EVIL);
});

test('a link whose words look like another address shows its real host, also in presentation mode', () => {
  const world = createWorld({ storage: { presenting: 'true' } });
  const isShown = (words, address = EVIL) => drawn(`[${words}](${address})`, world).querySelector('a').className === 'names-an-address';
  for (const words of ['https://paypal.com', 'paypal.com', 'www.paypal.com', 'PayPal.com/login', 'go to **paypal.com** now', 'pay\u200bpal.com', 'paypal .com', 'paypal\u2024com', 'paypal\u3002com',
    'paypal\uff0ecom', 'ｐaypal.com', '\u0440\u0430ypal.com', 'moc.lapyap\u202e', '`paypal.com`', 'paypal\\.com', '192.0.2.7', '2001:db8::1', '3221225991', '0xC0000207', 'localhost', 'me@paypal.com',
    `${'x'.repeat(201)}paypal.com`, 'http://evil.example/x']) {
    assert.ok(isShown(words), words);
    assert.equal(hostBeside(world.element('log').children.at(-1)), ' (evil.example)', words);
  }
  for (const words of ['paypal[.]com', 'paypal[.com', 'paypal(.)com', 'paypal{.}com', 'paypal [.] com', 'paypal[dot]com', 'paypal (dot) com', 'hxxps[:]//paypal', 'paypal. com', 'paypal . com', 'paypal. Com', 'paypal\uff3b.\uff3dcom', 'README.md/login',
    'https://readme.md', 'www.readme.md', 'Dr.Smith.com', 'dr.smith', 'paypal.md', 'secure-login.sh']) {
    assert.ok(isShown(words), words);
  }
  for (const words of ['the bank', 'Grafana v10.2', 'step 3', 'Dr Who?', 'yes/no at 10:30', 'README.md', 'the README.md file', 'CHANGELOG.md', 'Dr. Smith', 'by Dr. Smith and Mrs. Jones',
    'It ends here. Then it goes on', 'See p. 12', 'arr[0]', 'the note [1]', 'the (.env) file', 'app.js and notes.txt']) assert.ok(!isShown(words), words);
  assert.ok(!isShown('evil.example'));
  const styles = fs.readFileSync(path.join(RENDERER, 'style.css'), 'utf8');
  const [hidden, shown] = ['.presenting .link-host { display: none; }', '.presenting .names-an-address + .link-host { display: inline; }'].map((rule) => styles.indexOf(rule));
  assert.ok(hidden > 0 && shown > hidden);
});

test('a link inside other marks has its host beside it too', () => {
  const link = `[the bank](${EVIL})`;
  for (const text of [`**${link}**`, `*${link}*`, `***${link}***`, `__${link}__`, `_see ${link}_`, `**a *b ${link}* c**`, `# ${link}`, `- one\n  - ${link}`, `> - **${link}**`,
    `| A |\n|---|\n| *${link}* |`, `[outer ${link} words](https://paypal.com)`]) {
    const reply = drawn(text);
    assert.equal(hostBeside(reply), ' (evil.example)', text);
    assert.equal(reply.querySelectorAll('.link-host').length, 1, text);
  }
});

const HOSTILE = [
  '<script>alert(1)</script>', '<img src=x onerror=alert(1)>', '<svg onload=alert(1)>', '<svg><script>alert(1)</script></svg>',
  '<iframe src="javascript:alert(1)"></iframe>', '<iframe srcdoc="<script>alert(1)</script>">', '<a href="javascript:alert(1)">x</a>',
  '<body onload=alert(1)>', '<details open ontoggle=alert(1)>', '<video><source onerror=alert(1)>', '<math><mtext></p><style><img src=x onerror=alert(1)>',
  '<style>*{display:none}</style>', '<link rel=stylesheet href=https://evil.example/x.css>', '<meta http-equiv=refresh content="0;url=https://evil.example">',
  '<base href=https://evil.example/>', '<form action=https://evil.example><input name=key></form>', '<object data=x></object>', '<embed src=x>',
  '<template><script>alert(1)</script></template>', '<!-- --><script>alert(1)</script>', '<![CDATA[<script>alert(1)</script>]]>', '</div></section><script>alert(1)</script>',
  '&lt;script&gt;alert(1)&lt;/script&gt;', '&#60;script&#62;alert(1)&#60;/script&#62;', '\u003cscript\u003ealert(1)\u003c/script\u003e',
  '[x](javascript:alert(1))', '[x](JaVaScRiPt:alert(1))', '[x](java\tscript:alert(1))', '[x](\u0001javascript:alert(1))', '[x](data:text/html,<script>alert(1)</script>)',
  '[x](vbscript:msgbox(1))', '[x](file:///etc/passwd)', '[x](blob:https://evil.example/1)', '[x](about:blank)', '[x](//evil.example/x)', '[x](/etc/passwd)',
  '[x](https://user:secret@evil.example/)', '[x](https://bank.example@evil.example/)', '[x](smb://evil.example/share)', '[x](ms-settings:privacy)', '[x](steam://run/1)',
  '![x](https://evil.example/pixel.png)', '![x](javascript:alert(1))', '![x" onerror="alert(1)](https://evil.example/p.png)',
  '[x](https://evil.example/"onmouseover="alert(1))', '[<img src=x onerror=alert(1)>](https://evil.example/)', '[x](<javascript:alert(1)>)',
  '**<script>alert(1)</script>**', '# <img src=x onerror=alert(1)>', '- <script>alert(1)</script>', '1. <svg onload=alert(1)>', '> <iframe src=x>',
  '| <script>alert(1)</script> |\n|---|\n| <img src=x onerror=alert(1)> |', '```html\n<script>alert(1)</script>\n```', '```"><script>alert(1)</script>\nx\n```',
  '`<img src=x onerror=alert(1)>`', 'https://evil.example/<script>alert(1)</script>', 'https://evil.example/"onclick="alert(1)', '\u0000<script>alert(1)</script>',
  '${alert(1)} {{constructor.constructor("alert(1)")()}}', '__proto__ [constructor](https://evil.example/__proto__)',
];

test('nothing a reply holds becomes anything but words and the known parts', () => {
  assert.ok(HOSTILE.length >= 40);
  const world = createWorld();
  for (const text of HOSTILE) {
    const reply = drawn(text, world);
    for (const node of reply.descendants()) {
      assert.ok(DRAWN_TAGS.has(node.tag), `${text} drew ${node.tag}`);
      assert.equal(node.html, undefined, text);
      assert.deepEqual(node.attrs, {}, text);
      if (node.tag === 'a') assert.equal(node.href, webPageUrl(node.href), text);
      if (node.tag !== 'a') for (const field of LINK_FIELDS) assert.ok(!node[field], text);
      if (node.tag !== 'a' && !node.classList.contains('code-copy')) assert.deepEqual(node.listeners, {}, text);
    }
  }
});

test('the code that draws a reply never hands text to the page as HTML', () => {
  const source = fs.readFileSync(path.join(RENDERER, 'markdown.js'), 'utf8');
  assert.doesNotMatch(source, /innerHTML|outerHTML|insertAdjacentHTML|createContextualFragment|DOMParser|document\.write/);
});

test('what is already on the page stays the same element while more text arrives', () => {
  const world = createWorld();
  world.context.stream = { kind: 'chat' };
  const say = (text) => { world.context.event = chunk(text); world.run('handle(event, stream)'); };
  say('First words.\n\n- one\n- two');
  const reply = world.context.stream.reply;
  const [first, list] = reply.children;
  say('\n- three\n\nLast');
  assert.equal(reply.children[0], first);
  assert.equal(reply.children[1], list);
  assert.equal(reply.children.map(outline).join(''), '<p>First words.</p><ul><li>one</li><li>two</li><li>three</li></ul><p>Last</p>');
  const items = [...list.children];
  say(' words.\n\n| A | B |\n|---|---|\n| 1 | 2 |');
  assert.deepEqual([...list.children], items);
  const [row] = reply.querySelector('tbody').children;
  say('\n| 3 | 4 |');
  assert.equal(reply.querySelector('tbody').children[0], row);
  assert.equal(reply.querySelector('table').textContent, 'AB1234');
});

test('a reply that arrives in small pieces ends the same as one that came whole', () => {
  const whole = 'A (b)\n\n- one\n  - in\n\n  more\n- two\n\n1. x\n2. y\n\n| A | B |\n|---|--:|\n| 1 | 2 |\n| 3 |\n\n> q\n> r\n\n```js\na\n\nb\n```\n# End';
  for (const size of [1, 2, 3, 7]) {
    const world = createWorld();
    world.context.reply = drawn('', world);
    for (let start = 0; start < whole.length; start += size) {
      world.context.piece = whole.slice(start, start + size);
      world.run('replyText.add(reply, piece)');
    }
    world.run('replyText.finish(reply)');
    assert.equal(world.context.reply.children.map(outline).join(''), shape(whole), `pieces of ${size}`);
  }
});

test('the first row of a table waits until it is known to be one', async () => {
  const world = createWorld();
  world.context.stream = { kind: 'chat' };
  const say = (text) => { world.context.event = chunk(text); world.run('handle(event, stream)'); };
  say('Trains:\n| Train | Time |');
  const reply = world.context.stream.reply;
  assert.equal(reply.textContent, 'Trains:');
  say('\n|---|---|');
  assert.equal(reply.children[1].querySelectorAll('th').length, 2);
  world.context.stream = { kind: 'chat' };
  say('| not a table');
  world.run('replyText.finish(stream.reply)');
  assert.equal(world.context.stream.reply.textContent, '| not a table');
});

test('a person who scrolled up to read is left there while more text arrives', () => {
  const world = createWorld();
  const log = world.element('log');
  world.context.stream = { kind: 'chat' };
  const say = (text) => { world.context.event = chunk(text); world.run('handle(event, stream)'); };
  say('One.');
  Object.assign(log, { scrollHeight: 2000, clientHeight: 500, scrollTop: 300 });
  say(' Two.');
  assert.equal(log.scrollTop, 300);
  log.scrollTop = 1490;
  say(' Three.');
  assert.equal(log.scrollTop, 2000);
});

test('an earlier chat comes back with its lists', async () => {
  const world = createWorld({ routes: { 'GET /history': async () => ({ status: 200, body: { messages: [{ role: 'assistant', content: '- a\n- b (c)', time: 1 }] } }) } });
  await settleAll();
  await world.run('loadHistory()');
  assert.equal(outline(world.element('log').querySelector('ul')), '<ul><li>a</li><li>b (c)</li></ul>');
});

test('text made to be slow is read quickly', () => {
  const longest = 20000;
  const world = createWorld();
  world.context.allRead = (reading) => { for (;;) { const { done, value } = reading.next(); if (done) return value; } };
  const pieces = ['*', '**a ', '`', '`a ', '[', '[a](', '[a](b', '(', '_', '__a ', '*a **b ', '> ', '- ', '| ', '|a', '#', ' ', '# a ', '~', '1. ', 'https://a.b/)', 'a.', 'a-', '\\', '- - ', '\n', '\n- a', '  - a\n', '|a|\n|-|\n', '***a'];
  for (const piece of pieces) {
    world.context.written = piece.repeat(Math.ceil(longest / piece.length)).slice(0, longest);
    for (const [before, after] of [['', ''], ['# ', ' x'], ['[', '](https://a.example)']]) {
      Object.assign(world.context, { before, after });
      const began = process.hrtime.bigint();
      world.run('allRead(readBlocks((before + written + after).split("\\n"))).forEach((block) => inlineParts(block.source))');
      const took = Number(process.hrtime.bigint() - began) / 1e6;
      assert.ok(took < SLOWEST_READ_MS, `${JSON.stringify(before + piece)} took ${took} ms`);
    }
  }
});

const MOST_WORK_AT_ONCE = 200;
const LONG_REPLIES = {
  'a table of 5,000 cells': `| A | B | C | D | E |\n|---|---|---|---|---|\n${'| one | **two** | three | 4 | [five](https://five.example/x) |\n'.repeat(1000)}`,
  'every kind of part': '## Part\n\nSome **bold** words and [a link](https://example.com/1).\n\n- one\n  - in\n- two\n\n> said\n\n```js\nlet a;\n```\n\n'.repeat(400),
  'one list': '- an item\n'.repeat(4000),
  'one quote': '> - an item\n'.repeat(3000),
  'one paragraph': 'some **bold** words '.repeat(3000),
};

function worldThatCountsWork() {
  const world = createWorld();
  const { createElement, createTextNode } = world.document;
  let elements = 0;
  const work = { most: 0 };
  world.document.createElement = (tag) => { elements += 1; world.clock += 1; return createElement(tag); };
  world.document.createTextNode = (text) => { world.clock += 1; return createTextNode(text); };
  const measured = (step) => { const began = world.clock; step(); work.most = Math.max(work.most, world.clock - began); };
  const drawTheRest = () => {
    while (world.timers.some((timer) => !timer.cleared)) for (const timer of world.timers.splice(0)) if (!timer.cleared) measured(timer.callback);
  };
  return { world, work, measured, drawTheRest, elements: () => elements };
}

for (const [name, text] of Object.entries(LONG_REPLIES)) {
  test(`a long reply is drawn in short turns: ${name}`, () => {
    const { world, work, measured, drawTheRest } = worldThatCountsWork();
    world.timers.length = 0;
    world.context.written = text;
    measured(() => { world.context.reply = world.run("add('arty', written)"); });
    assert.ok(world.context.reply.textContent.length < text.length / 4);
    drawTheRest();
    assert.ok(work.most <= MOST_WORK_AT_ONCE, `${work.most} at once`);
    assert.equal(world.context.reply.children.map(outline).join(''), shape(text));
  });

  test(`a long reply that arrives at once ends the same, without drawing its parts again: ${name}`, () => {
    const { world, work, measured, drawTheRest, elements } = worldThatCountsWork();
    world.timers.length = 0;
    world.context.stream = { kind: 'chat' };
    const size = 100;
    measured(() => {
      for (let start = 0; start < text.length; start += size) {
        world.context.event = chunk(text.slice(start, start + size));
        world.run('handle(event, stream)');
      }
      world.run('replyText.finish(stream.reply)');
    });
    drawTheRest();
    const { reply } = world.context.stream;
    assert.ok(work.most <= MOST_WORK_AT_ONCE, `${work.most} at once`);
    assert.ok(elements() <= 2 * reply.descendants().length + size, `${elements()} elements made`);
    assert.equal(reply.children.map(outline).join(''), shape(text));
  });
}

test('a long paragraph stays on the page while its next words are added', () => {
  const { world, drawTheRest } = worldThatCountsWork();
  world.timers.length = 0;
  const text = LONG_REPLIES['one paragraph'];
  world.context.reply = drawn(text, world);
  drawTheRest();
  const { length } = world.context.reply.textContent;
  world.run("replyText.add(reply, 'and more')");
  assert.ok(world.timers.length > 0);
  assert.ok(world.context.reply.textContent.length >= length);
  drawTheRest();
  assert.match(world.context.reply.textContent, /and more$/);
  assert.equal(world.context.reply.children.length, 1);
});

test('an address in a long paragraph is never cut in two', () => {
  const world = createWorld();
  const long = `https://example.com/${'a'.repeat(1500)}`;
  const spaced = '[the page of the bank. It is long](https://example.com/bank)';
  const addressesIn = (text) => {
    world.context.written = text;
    return world.run('inlinePieces(written).flatMap((piece) => inlineParts(piece)).filter((part) => part.address).map((part) => part.address)').join(' ');
  };
  for (let before = 900; before <= 1010; before += 1) {
    const rest = ' and so on'.repeat(600);
    for (const [link, address] of [[spaced, 'https://example.com/bank'], ['https://example.com/x_y', 'https://example.com/x_y'], [long, long], [`[it](${long})`, long]]) {
      assert.equal(addressesIn(`${'字'.repeat(before)}${link}${rest}`), address, `${before} ${link.slice(0, 30)}`);
      assert.equal(addressesIn(`${'word '.repeat(before / 5)}${link}${rest}`), address, `${before} words ${link.slice(0, 30)}`);
    }
  }
  world.context.written = `${'字'.repeat(990)}${long}${' and so on'.repeat(600)}`;
  assert.equal(world.run('inlinePieces(written)').join(''), world.context.written);
});

function worldWithALog() {
  const world = createWorld();
  const log = world.element('log');
  world.context.stream = { kind: 'chat' };
  const say = (text) => { world.context.event = chunk(text); world.run('handle(event, stream)'); };
  Object.assign(log, { clientWidth: 400, clientHeight: 500, scrollHeight: 2000 });
  say('One.');
  const scrollTo = (top) => { log.scrollTop = top; for (const handler of log.listeners.scroll ?? []) handler(); };
  return { log, say, scrollTo, noticeTheSize: () => world.resized.forEach((notice) => notice()) };
}

test('a window resized in the middle of a reply goes on following the end', () => {
  for (const isNoticed of [true, false]) {
    const { log, say, noticeTheSize } = worldWithALog();
    assert.equal(log.scrollTop, 2000);
    Object.assign(log, { clientWidth: 200, scrollHeight: 4000 });
    if (isNoticed) noticeTheSize();
    if (isNoticed) assert.equal(log.scrollTop, 4000);
    say(' Two.');
    assert.equal(log.scrollTop, 4000);
  }
});

test('a person who scrolled up is left there when the window is resized', () => {
  const { log, say, scrollTo, noticeTheSize } = worldWithALog();
  scrollTo(300);
  Object.assign(log, { clientWidth: 200, scrollHeight: 4000 });
  noticeTheSize();
  say(' Two.');
  assert.equal(log.scrollTop, 300);
  scrollTo(3490);
  Object.assign(log, { clientHeight: 300 });
  say(' Three.');
  assert.equal(log.scrollTop, 4000);
});
