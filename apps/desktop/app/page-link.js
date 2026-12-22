'use strict';

const WEB_PROTOCOLS = ['http:', 'https:'];
const LONGEST_ADDRESS = 2000;

function webPageUrl(address) {
  if (typeof address !== 'string' || address.length > LONGEST_ADDRESS) return '';
  try {
    const url = new URL(address);
    return WEB_PROTOCOLS.includes(url.protocol) && !url.username && !url.password ? url.href : '';
  } catch {
    return '';
  }
}

module.exports = { webPageUrl };
