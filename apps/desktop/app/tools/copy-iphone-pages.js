'use strict';

const fs = require('node:fs');
const path = require('node:path');

const IPHONE = path.join(__dirname, '..', '..', '..', 'ios', 'js');
const COPY = path.join(__dirname, '..', 'renderer', 'iphonepages.js');
const MODULES = ['dom', 'ownpc', 'ownpcpage', 'settingsfields', 'connectionfields', 'extraruntimes', 'homedevices', 'modelshelf', 'settingspages', 'livecamera'];
const FOR_THE_WINDOW = ['HolderFeed', 'handBack', 'holderLine', 'renderOwnPc', 'renderSettingsHome', 'LiveCamera', 'MODEL_CANT_SEE', 'h', 'showToast', 'twoStepButton', 'withBusy', 'formatMoment', 'fromUnixSeconds'];
const IMPORT = /^import (\{[^}]+\}) from "\.\/(\w+)\.js";$/gm;
const EXPORT = /^export (?=(?:async )?(?:const|function|class) (\w+))/gm;

function wrapped(name) {
  const source = fs.readFileSync(path.join(IPHONE, `${name}.js`), 'utf8').trim();
  const given = [...source.matchAll(EXPORT)].map(([, exported]) => exported);
  const body = source.replace(IMPORT, 'const $1 = $2;').replace(EXPORT, '').replaceAll('iPhone', 'computer');
  return `const ${name} = (() => {\n${body}\nreturn { ${given.join(', ')} };\n})();`;
}

function build() {
  return `'use strict';

const { ${FOR_THE_WINDOW.join(', ')} } = (() => {
const api = { ANSWERED_VIA: 'desktop' };
${MODULES.map(wrapped).join('\n')}
return { ...dom, ...ownpc, ...ownpcpage, ...settingspages, ...livecamera };
})();
`;
}

if (require.main === module) fs.writeFileSync(COPY, build());

module.exports = { build, COPY };
