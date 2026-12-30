import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";

const pages = new URL("../js/", import.meta.url);
const swiftFile = (name) => readFileSync(new URL(`../../ios-native/Arty/${name}`, import.meta.url), "utf8");
const rules = swiftFile("Logic/PageRequest.swift");
const scripts = readdirSync(pages).filter((name) => name.endsWith(".js")).map((name) => ({ name, text: readFileSync(new URL(name, pages), "utf8") }));

const found = (text, pattern) => [...text.matchAll(pattern)].map(([, word]) => word);
const listIn = (text, name) => {
  const [, listed] = text.match(new RegExp(`let ${name}(?:: Set<String>)? = \\[([^\\]]*)\\]`));
  return found(listed, /"([^"]+)"/g);
};
const lower = (names) => [...new Set(names.map((name) => name.toLowerCase()))];
const missing = (names, allowed) => lower(names).filter((name) => !allowed.includes(name));

const HEADER_WORD = /["'`]((?:[A-Z][A-Za-z0-9]*-)+[A-Z][A-Za-z0-9]*)["'`]/g;
const HEADER_LIST = /headers(?:\s*=|:)\s*\{([^}]*)\}/g;
const PLAIN_NAME = /(?:^|[{,\s])([A-Z][A-Za-z]*):/g;
const READ_BY_NAME = /headers\??\.get\??\.?\(["'`]([^"'`]+)["'`]\)/g;
const READ_BY_CONSTANT = /headers\??\.get\??\.?\(([A-Z_]+)\)/g;
const PATH_WORD = /["'`](\/[a-z][a-z0-9-]+(?:\/[^"'`\s<$]*)?)/g;
const ROOT = /const ROOT = "([^"]+)"/;
const NOT_A_HEADER = { "approvecomputer.js": ["ABCD-EFGH"] };
const ONLY_IN_A_BROWSER = { "appupdate.js": ["/download/manifest.json", "/download/"], "artybox.js": ["/artybox/"] };
const READ_ONLY_IN_A_BROWSER = { "appupdate.js": ["content-length"] };
const FROM_THE_APP_ITSELF = { "nativeinbox.js": ["/shared/"] };

const without = (names, exempt = []) => names.filter((name) => !exempt.includes(name));
const constantIn = (text, name) => text.match(new RegExp(`const ${name} = "([^"]+)"`))[1];
const headersRead = ({ name, text }) => without([...found(text, READ_BY_NAME), ...found(text, READ_BY_CONSTANT).map((constant) => constantIn(text, constant))],
  READ_ONLY_IN_A_BROWSER[name]);
const headersSent = (script) => without([...found(script.text, HEADER_WORD), ...found(script.text, HEADER_LIST).flatMap((list) => found(list, PLAIN_NAME))],
  [...headersRead(script), ...(NOT_A_HEADER[script.name] ?? [])]);

function addressesOf({ name, text }) {
  const root = text.match(ROOT)?.[1];
  const words = without(found(text, PATH_WORD), [...(ONLY_IN_A_BROWSER[name] ?? []), ...(FROM_THE_APP_ITSELF[name] ?? [])]);
  return words.map((path) => (root && !path.startsWith(root) ? root + path : path));
}

test("every header a page sends is let through by the native app or put on by it", () => {
  const ownHeaders = lower(found(rules, /headers\["([^"]+)"\]/g));
  const sent = scripts.flatMap(headersSent);
  assert.ok(sent.includes("X-Filename") && sent.includes("Authorization") && sent.includes("Accept"), "the pages were read");
  assert.deepEqual(missing(sent, [...listIn(rules, "passedHeaders"), ...ownHeaders]), []);
});

test("every header a page reads from an answer is handed to it by the native app", () => {
  const read = scripts.flatMap(headersRead);
  assert.ok(read.length > 0, "the pages were read");
  assert.deepEqual(missing(read, listIn(rules, "answeredHeaders")), []);
});

test("every address and method a page uses is one the native app asks the server for", () => {
  const allowed = listIn(rules, "allowedPrefixes");
  const addresses = scripts.flatMap(addressesOf);
  assert.ok(addresses.includes("/v1/own-pc/take") && addresses.includes("/v1/models?remote=1"), "the pages were read");
  assert.deepEqual(addresses.filter((path) => !allowed.some((prefix) => path.startsWith(prefix))), []);
  const methods = scripts.flatMap(({ text }) => found(text, /["'`](GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS)["'`]/g));
  assert.deepEqual(without([...new Set(methods)], listIn(rules, "allowedMethods")), []);
});

test("a key typed on a page is read by the native app and sent in place of its own", () => {
  assert.match(rules, /message\["typedKey"\]/);
  assert.match(swiftFile("PageBridge.swift"), /typedKey: wanted\.typedKey/);
  assert.match(swiftFile("ServerClient.swift"), /credentialsToSend\(connection\.credentials, typedKey: typedKey\)/);
});

test("the native app takes the typed key alone, keeps its own way in and refuses a key that could be more than one line", () => {
  const client = swiftFile("ServerClient.swift");
  assert.match(rules, /guard let typedKey else \{ return own \}\s+return Credentials\(key: typedKey, accessId: own\.accessId, accessSecret: own\.accessSecret\)/);
  const [, pattern] = rules.match(/typedKeyPattern = "\^(\S+)\\\\z"/);
  for (const [typed, isKey] of [["typed-key", true], ["", false], ["a b", false], ["a\r\nHost: x", false], ["caf\u00e9", false], ["x".repeat(513), false]]) {
    assert.equal(new RegExp(`^${pattern}$`).test(typed), isKey, typed.slice(0, 12));
  }
  assert.match(rules, /if let typedKey, typedKey\.range\(of: typedKeyPattern, options: \.regularExpression\) == nil \{ return nil \}/);
  assert.match(client, /credentialHeaders\(sender, for: keyUse/);
  assert.match(client, /headers\.merging\(own, uniquingKeysWith: \{ \$1 \}\)/);
  assert.match(client, /urlRequest\(method, path, headers: headers, keyUse: keyUse, typedKey: typedKey\)/);
});
