"use strict";

/**
 * Coffee Rating Application — Frontend Controller
 *
 * Key guarantees:
 * - Vote counts displayed on the page always come from the server response
 *   (no optimistic local +1 increments).
 * - Vote buttons are never disabled while a request is in flight, so rapid
 *   clicks each send their own POST /items/<id>/vote request.
 * - Because network replies can arrive out of order, a reply is only applied
 *   if its vote count is strictly greater than the currently displayed count
 *   for that item (counts never go backwards).
 * - Reordering uses FLIP (First, Last, Invert, Play) transform animations
 *   and respects prefers-reduced-motion.
 */

const coffeeListEl = document.getElementById("coffee-list");
const totalVotesEl = document.getElementById("total-votes");
const liveAnnouncerEl = document.getElementById("live-announcer");
const toastContainerEl = document.getElementById("toast-container");

const reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");

// Authoritative client state keyed by item id.
const itemsById = new Map();
const cardById = new Map();

function createSvgIcon(pathDefinitions, viewBox = "0 0 24 24") {
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("viewBox", viewBox);
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.5");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");

  for (const attrs of pathDefinitions) {
    const el = document.createElementNS(svgNS, attrs.tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key !== "tag") {
        el.setAttribute(key, value);
      }
    }
    svg.appendChild(el);
  }
  return svg;
}

function createCrownIcon() {
  return createSvgIcon([
    {
      tag: "path",
      d: "M3 18h18l-1.5-9-4.5 4-3-6-3 6-4.5-4L3 18z",
    },
    {
      tag: "path",
      d: "M4 21h16",
    },
  ]);
}

function createPlusIcon() {
  return createSvgIcon([
    { tag: "path", d: "M12 5v14" },
    { tag: "path", d: "M5 12h14" },
  ]);
}

function createAlertIcon() {
  return createSvgIcon([
    { tag: "circle", cx: "12", cy: "12", r: "9" },
    { tag: "path", d: "M12 8v4" },
    { tag: "path", d: "M12 16h.01" },
  ]);
}

function showSkeletons(count = 6) {
  coffeeListEl.replaceChildren();
  for (let i = 0; i < count; i += 1) {
    const li = document.createElement("li");
    li.className = "skeleton-card";
    li.setAttribute("aria-hidden", "true");

    const rank = document.createElement("div");
    rank.className = "skeleton-line";

    const main = document.createElement("div");
    const title = document.createElement("div");
    title.className = "skeleton-line skeleton-title";
    const bar = document.createElement("div");
    bar.className = "skeleton-line skeleton-bar";
    main.append(title, bar);

    const btn = document.createElement("div");
    btn.className = "skeleton-line skeleton-btn";

    li.append(rank, main, btn);
    coffeeListEl.appendChild(li);
  }
}

function showToast(message) {
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.setAttribute("role", "status");

  const text = document.createElement("span");
  text.textContent = message;

  toast.append(createAlertIcon(), text);
  toastContainerEl.appendChild(toast);
  liveAnnouncerEl.textContent = message;

  window.setTimeout(() => {
    toast.remove();
  }, 4500);
}

function getSortedItems() {
  return Array.from(itemsById.values()).sort((a, b) => {
    if (b.votes !== a.votes) {
      return b.votes - a.votes;
    }
    return a.name.localeCompare(b.name);
  });
}

function buildCardElement(item) {
  const li = document.createElement("li");
  li.className = "coffee-card";
  li.dataset.id = String(item.id);

  const rankEl = document.createElement("span");
  rankEl.className = "coffee-rank";

  const mainEl = document.createElement("div");
  mainEl.className = "coffee-main";

  const headingEl = document.createElement("div");
  headingEl.className = "coffee-heading";

  const nameEl = document.createElement("h2");
  nameEl.className = "coffee-name";
  nameEl.textContent = item.name;

  const badgeEl = document.createElement("span");
  badgeEl.className = "leading-badge";
  badgeEl.hidden = true;
  const badgeText = document.createElement("span");
  badgeText.textContent = "Leading";
  badgeEl.append(createCrownIcon(), badgeText);

  headingEl.append(nameEl, badgeEl);

  const trackEl = document.createElement("div");
  trackEl.className = "progress-track";
  const fillEl = document.createElement("div");
  fillEl.className = "progress-fill";
  trackEl.appendChild(fillEl);

  mainEl.append(headingEl, trackEl);

  const actionsEl = document.createElement("div");
  actionsEl.className = "coffee-actions";

  const statEl = document.createElement("div");
  statEl.className = "vote-stat";

  const countEl = document.createElement("span");
  countEl.className = "vote-count";
  countEl.textContent = String(item.votes);

  const unitEl = document.createElement("span");
  unitEl.className = "vote-unit";
  unitEl.textContent = item.votes === 1 ? "vote" : "votes";

  statEl.append(countEl, unitEl);

  const buttonEl = document.createElement("button");
  buttonEl.type = "button";
  buttonEl.className = "vote-btn";
  buttonEl.setAttribute("aria-label", `Vote for ${item.name}`);

  const btnLabel = document.createElement("span");
  btnLabel.textContent = "Vote";
  buttonEl.append(createPlusIcon(), btnLabel);

  buttonEl.addEventListener("click", () => {
    submitVote(item.id);
  });

  actionsEl.append(statEl, buttonEl);
  li.append(rankEl, mainEl, actionsEl);

  cardById.set(item.id, {
    root: li,
    rankEl,
    nameEl,
    badgeEl,
    fillEl,
    countEl,
    unitEl,
  });

  return li;
}

function triggerPop(countEl) {
  if (reducedMotionQuery.matches) {
    return;
  }
  countEl.classList.remove("is-popping");
  // Force reflow so rapid consecutive updates restart the pop animation.
  void countEl.offsetWidth;
  countEl.classList.add("is-popping");
}

function renderList(changedItemId = null) {
  const sorted = getSortedItems();
  const maxVotes = sorted.length > 0 ? sorted[0].votes : 0;
  const totalVotes = sorted.reduce((sum, item) => sum + item.votes, 0);

  totalVotesEl.textContent = String(totalVotes);

  // Record "First" positions before DOM reordering for FLIP animation.
  const firstRects = new Map();
  if (!reducedMotionQuery.matches) {
    for (const item of sorted) {
      const refs = cardById.get(item.id);
      if (refs && refs.root.parentNode === coffeeListEl) {
        firstRects.set(item.id, refs.root.getBoundingClientRect());
      }
    }
  }

  // Ensure list only contains current item cards (clears initial skeletons).
  const fragment = document.createDocumentFragment();

  sorted.forEach((item, index) => {
    let refs = cardById.get(item.id);
    if (!refs) {
      buildCardElement(item);
      refs = cardById.get(item.id);
    }

    const isLeader = maxVotes > 0 && item.votes === maxVotes;
    const sharePercent = maxVotes > 0 ? (item.votes / maxVotes) * 100 : 0;

    refs.rankEl.textContent = `#${index + 1}`;
    refs.nameEl.textContent = item.name;
    refs.root.classList.toggle("is-leading", isLeader);
    refs.badgeEl.hidden = !isLeader;
    refs.fillEl.style.width = `${sharePercent.toFixed(1)}%`;

    const previousDisplayed = Number(refs.countEl.textContent);
    refs.countEl.textContent = String(item.votes);
    refs.unitEl.textContent = item.votes === 1 ? "vote" : "votes";

    if (changedItemId === item.id && item.votes !== previousDisplayed) {
      triggerPop(refs.countEl);
    }

    fragment.appendChild(refs.root);
  });

  coffeeListEl.replaceChildren(fragment);

  // "Last, Invert, Play" for any cards whose vertical position changed.
  if (!reducedMotionQuery.matches && firstRects.size > 0) {
    for (const item of sorted) {
      const first = firstRects.get(item.id);
      const refs = cardById.get(item.id);
      if (!first || !refs) {
        continue;
      }
      const last = refs.root.getBoundingClientRect();
      const deltaY = first.top - last.top;
      if (Math.abs(deltaY) < 1) {
        continue;
      }

      refs.root.style.transition = "none";
      refs.root.style.transform = `translateY(${deltaY}px)`;
      void refs.root.offsetWidth;
      refs.root.style.transition = "transform 250ms cubic-bezier(0.22, 1, 0.36, 1)";
      refs.root.style.transform = "translateY(0)";

      window.setTimeout(() => {
        refs.root.style.transition = "";
        refs.root.style.transform = "";
      }, 260);
    }
  }
}

async function fetchItems() {
  try {
    const response = await fetch("/items", {
      headers: { Accept: "application/json" },
    });
    if (!response.ok) {
      let errorMsg = `Failed to load coffees (${response.status}).`;
      try {
        const body = await response.json();
        if (body && body.error) {
          errorMsg = body.error;
        }
      } catch (_err) {
        // Ignore JSON parse error on non-JSON error body.
      }
      showToast(errorMsg);
      return;
    }

    const items = await response.json();
    itemsById.clear();
    cardById.clear();
    for (const item of items) {
      itemsById.set(item.id, item);
    }
    renderList();
  } catch (_err) {
    showToast("Network error while loading coffees.");
  }
}

async function submitVote(itemId) {
  try {
    const response = await fetch(`/items/${itemId}/vote`, {
      method: "POST",
      headers: { Accept: "application/json" },
    });

    if (response.status === 404) {
      let errorMsg = "Item not found.";
      try {
        const body = await response.json();
        if (body && body.error) {
          errorMsg = body.error;
        }
      } catch (_err) {
        // Use fallback message.
      }
      showToast(errorMsg);
      await fetchItems();
      return;
    }

    if (!response.ok) {
      let errorMsg = `Vote failed (${response.status}).`;
      try {
        const body = await response.json();
        if (body && body.error) {
          errorMsg = body.error;
        }
      } catch (_err) {
        // Use fallback message.
      }
      showToast(errorMsg);
      return;
    }

    const updatedItem = await response.json();
    const current = itemsById.get(updatedItem.id);

    // Guard against out-of-order replies: votes on the page never decrease.
    if (!current || updatedItem.votes > current.votes) {
      itemsById.set(updatedItem.id, updatedItem);
      renderList(updatedItem.id);
      liveAnnouncerEl.textContent = `${updatedItem.name} now has ${updatedItem.votes} ${
        updatedItem.votes === 1 ? "vote" : "votes"
      }.`;
    }
  } catch (_err) {
    showToast("Network error while submitting your vote.");
  }
}

// Initial load: show skeletons immediately, then fetch server state.
showSkeletons(6);
fetchItems();
