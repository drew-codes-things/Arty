const TOLERANCE_PX = 1;

export function seenLines() {
  let count = 0;
  let height = 0;
  let seen = new Set();
  let isAllSeen = false;
  return {
    get isAllSeen() { return isAllSeen; },
    see(lines, view) {
      if (isAllSeen || !lines.length) return;
      const heightNow = lines.at(-1).bottom - lines[0].top;
      if (lines.length !== count || Math.abs(heightNow - height) > TOLERANCE_PX) {
        seen = new Set();
        count = lines.length;
        height = heightNow;
      }
      lines.forEach((line, index) => {
        if (line.top >= view.top - TOLERANCE_PX && line.bottom <= view.bottom + TOLERANCE_PX) seen.add(index);
      });
      isAllSeen = seen.size === lines.length;
    },
  };
}

function linesOf(element) {
  const text = document.createRange();
  text.selectNodeContents(element);
  return [...text.getClientRects()];
}

function viewOf(element, box) {
  const screen = element.closest(".remote-screen");
  const around = [element.closest(".view"), element === box ? box : null].filter(Boolean).map((part) => part.getBoundingClientRect());
  const tops = [...around.map((part) => part.top), screen?.querySelector(".remote-header")?.getBoundingClientRect().bottom, globalThis.visualViewport?.offsetTop];
  const bottoms = [...around.map((part) => part.bottom), screen?.querySelector(".remote-dock")?.getBoundingClientRect().top,
    globalThis.visualViewport && globalThis.visualViewport.offsetTop + globalThis.visualViewport.height];
  return { top: Math.max(...tops.filter(Number.isFinite)), bottom: Math.min(...bottoms.filter(Number.isFinite)) };
}

function hasMoreBelow(box) {
  return Boolean(box) && box.scrollTop + box.clientHeight < box.scrollHeight - TOLERANCE_PX;
}

export function hideSignOnceSeen(sign, heading, box) {
  if (typeof ResizeObserver !== "function") return;
  const parts = [heading, box].filter(Boolean).map((element) => ({ element, lines: seenLines() }));
  let wasNeeded = false;
  const look = () => {
    if (!heading.getClientRects().length) return;
    parts.forEach(({ element, lines }) => lines.see(linesOf(element), viewOf(element, box)));
    const isMore = hasMoreBelow(box) || parts.some(({ lines }) => !lines.isAllSeen);
    wasNeeded ||= isMore;
    sign.hidden = !wasNeeded;
    sign.style.visibility = isMore ? "visible" : "hidden";
  };
  const sizes = new ResizeObserver(look);
  parts.forEach(({ element }) => sizes.observe(element));
  const onMove = () => {
    if (heading.isConnected) {
      look();
      return;
    }
    document.removeEventListener("scroll", onMove, true);
    globalThis.removeEventListener("resize", onMove);
    document.fonts?.removeEventListener("loadingdone", onMove);
  };
  document.addEventListener("scroll", onMove, { capture: true, passive: true });
  globalThis.addEventListener("resize", onMove);
  document.fonts?.addEventListener("loadingdone", onMove);
}
