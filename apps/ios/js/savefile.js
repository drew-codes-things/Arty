import { h } from "./dom.js";
import { nativeApp } from "./native.js";

function canShare(file) {
  return Boolean(globalThis.navigator?.canShare?.({ files: [file] }));
}

export async function saveFile(blob, name, url = null) {
  const native = nativeApp();
  if (native) return native.shareFile(blob, name);
  const file = new File([blob], name, { type: blob.type });
  try {
    if (canShare(file)) return await navigator.share({ files: [file] });
  } catch (error) {
    if (error.name === "AbortError") return undefined;
  }
  h("a", { href: url ?? URL.createObjectURL(blob), download: name }).click();
  return undefined;
}

export async function copyText(text) {
  const native = nativeApp();
  if (native) return native.post({ kind: "copy", text });
  return navigator.clipboard.writeText(text);
}
