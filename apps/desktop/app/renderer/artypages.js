'use strict';

const BRAIN_ROOT = '/v1';
const OWNER_KEY_HEADER = 'X-Arty-Owner-Key';
const PAGE_TIMEOUT_MS = 45000;
const NO_CONNECTION = 0;
const NO_WORDS = 'Arty’s server sent an answer this app doesn’t understand.';

function pageError(status, message, answer, neverSent = false) {
  return Object.assign(new Error(message), { status, answer, ...(neverSent ? { neverSent } : {}) });
}

async function refusalOf(response) {
  const answer = await response.json().catch(() => null);
  const status = answer?.unreached ? NO_CONNECTION : response.status;
  return pageError(status, answer?.error?.message || `Arty’s server answered ${response.status}.`, answer, answer?.unsent === true);
}

class BrainPages {
  constructor(typedKey = '') {
    this.typedKey = typedKey;
  }

  withKey(typedKey) {
    return new BrainPages(typedKey);
  }

  async exchange(method, path, { json, headers = {}, timeoutMs = PAGE_TIMEOUT_MS } = {}) {
    const sent = { ...headers, ...(this.typedKey ? { [OWNER_KEY_HEADER]: encodeURIComponent(this.typedKey) } : {}) };
    const body = json === undefined ? {} : { body: JSON.stringify(json) };
    if (body.body) sent['Content-Type'] = 'application/json';
    let response;
    try {
      response = await api(path.replace(BRAIN_ROOT, ''), { method, headers: sent, ...body, signal: AbortSignal.timeout(timeoutMs) });
    } catch (error) {
      throw pageError(NO_CONNECTION, `Can’t reach Arty’s local service: ${error.message}`, undefined, error.neverSent === true);
    }
    if (!response.ok) throw await refusalOf(response);
    return response;
  }

  async request(method, path, json, timeoutMs) {
    const response = await this.exchange(method, path, { json, timeoutMs });
    try {
      return await response.json();
    } catch {
      throw pageError(response.status, NO_WORDS);
    }
  }

  settingsOverview() {
    return this.request('GET', '/v1/settings');
  }

  settingsGroup(group) {
    return this.request('GET', `/v1/settings/${encodeURIComponent(group)}`);
  }

  saveSettings(group, change) {
    return this.request('PUT', `/v1/settings/${encodeURIComponent(group)}`, { ...change, via: 'desktop' });
  }

  testConnection(id, provider, agreed) {
    return this.request('POST', '/v1/settings/connections/test', { id, provider, ...(agreed ? { agreed } : {}) });
  }

  onlineModels() {
    return this.request('GET', '/v1/online-models');
  }

  trustOnlineModel(provider, change) {
    return this.request('PUT', `/v1/online-models/${encodeURIComponent(provider)}/trust`, change);
  }

  startCheckUp(model) {
    return this.request('POST', '/v1/models/check-up', { model });
  }

  extraRuntimes(model) {
    return this.request('GET', `/v1/engine/extra-runtimes${model ? `?model=${encodeURIComponent(model)}` : ''}`);
  }

  changeExtraRuntimes(change) {
    return this.request('POST', '/v1/engine/extra-runtimes', change);
  }

  engineModels() {
    return this.request('GET', '/v1/engine/models');
  }

  modelDownload() {
    return this.request('GET', '/v1/engine/models/download');
  }

  changeEngineModels(change) {
    return this.request('POST', '/v1/engine/models', change);
  }

  async settingsVersions() {
    return (await this.request('GET', '/v1/settings/versions')).versions ?? [];
  }

  checkSettingsUndo(id, keys) {
    return this.request('POST', `/v1/settings/versions/${encodeURIComponent(id)}/check`, { keys });
  }

  undoSettings(id, change) {
    return this.request('POST', `/v1/settings/versions/${encodeURIComponent(id)}/undo`, { ...change, via: 'desktop' });
  }
}
