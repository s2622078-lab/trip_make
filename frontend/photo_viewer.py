"""Fullscreen iPhone-Photos-style modal viewer and scroll helper using st.components.v2."""

from __future__ import annotations

from typing import Any

import streamlit as st

_VIEWER_HTML = """
<div class="pv-backdrop" role="dialog" aria-modal="true" aria-label="写真プレビュー">
  <div class="pv-topbar">
    <button type="button" class="pv-btn pv-close-btn" data-role="close" aria-label="閉じる">
      <span class="pv-close-x">×</span>
      <span>完了</span>
    </button>
    <div class="pv-meta">
      <div class="pv-filename" data-role="filename"></div>
      <div class="pv-submeta" data-role="submeta"></div>
    </div>
    <button type="button" class="pv-btn pv-select-btn" data-role="toggle-select" aria-pressed="false">
      <span class="pv-check-circle" data-role="check-icon"></span>
      <span data-role="select-label">選択</span>
    </button>
  </div>

  <div class="pv-stage" data-role="stage">
    <button type="button" class="pv-nav pv-nav-prev" data-role="prev" aria-label="前の写真">
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 18 9 12 15 6"></polyline></svg>
    </button>

    <div class="pv-media-wrap" data-role="media-wrap">
      <img class="pv-img" data-role="img" alt="" draggable="false" />
      <div class="pv-selected-badge" data-role="selected-badge">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg>
        <span>選択済み</span>
      </div>
    </div>

    <button type="button" class="pv-nav pv-nav-next" data-role="next" aria-label="次の写真">
      <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"></polyline></svg>
    </button>
  </div>

  <div class="pv-footer">
    <div class="pv-footer-left">
      <span class="pv-counter" data-role="counter">1 / 1</span>
      <span class="pv-kbd-hint">← → で切替 / Esc で閉じる</span>
    </div>
    <div class="pv-footer-right">
      <span class="pv-selected-count" data-role="selected-count">選択中: 0枚</span>
      <button type="button" class="pv-cta-btn" data-role="create-collage">
        コラージュを作成
      </button>
    </div>
  </div>
</div>
"""

_VIEWER_CSS = """
.pv-backdrop {
  position: fixed;
  inset: 0;
  z-index: 999999;
  background: rgba(8, 8, 10, 0.97);
  color: #F8FAFC;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  font-family: -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Segoe UI", sans-serif;
  user-select: none;
  -webkit-user-select: none;
  overscroll-behavior: contain;
}

.pv-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 18px;
  background: linear-gradient(180deg, rgba(0, 0, 0, 0.72) 0%, rgba(0, 0, 0, 0) 100%);
  z-index: 3;
}

.pv-meta {
  flex: 1;
  min-width: 0;
  text-align: center;
}

.pv-filename {
  font-size: 14px;
  font-weight: 600;
  color: #F8FAFC;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.pv-submeta {
  font-size: 12px;
  color: #94A3B8;
  margin-top: 2px;
}

.pv-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid rgba(255, 255, 255, 0.22);
  background: rgba(255, 255, 255, 0.12);
  color: #FFFFFF;
  border-radius: 999px;
  padding: 8px 14px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  backdrop-filter: blur(10px);
  transition: background-color 0.15s ease, border-color 0.15s ease, transform 0.1s ease;
  flex-shrink: 0;
}

.pv-btn:hover {
  background: rgba(255, 255, 255, 0.22);
}

.pv-btn:active {
  transform: scale(0.97);
}

.pv-close-x {
  font-size: 18px;
  line-height: 1;
}

.pv-select-btn.is-selected {
  background: #2563EB;
  border-color: #60A5FA;
  color: #FFFFFF;
}

.pv-select-btn.is-selected:hover {
  background: #1D4ED8;
}

.pv-check-circle {
  width: 18px;
  height: 18px;
  border-radius: 999px;
  border: 2px solid rgba(255, 255, 255, 0.78);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
}

.pv-select-btn.is-selected .pv-check-circle {
  background: #FFFFFF;
  border-color: #FFFFFF;
  color: #2563EB;
}

.pv-stage {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 8px 56px;
  overflow: hidden;
  touch-action: pan-y;
}

.pv-media-wrap {
  position: relative;
  max-width: 100%;
  max-height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: transform 0.2s ease, opacity 0.18s ease;
}

.pv-img {
  max-width: 100%;
  max-height: calc(100vh - 168px);
  object-fit: contain;
  border-radius: 8px;
  box-shadow: 0 12px 40px rgba(0, 0, 0, 0.65);
  transition: box-shadow 0.18s ease;
}

.pv-media-wrap.is-selected .pv-img {
  box-shadow: 0 0 0 3px #3B82F6, 0 14px 44px rgba(37, 99, 235, 0.4);
}

.pv-selected-badge {
  position: absolute;
  top: 10px;
  right: 10px;
  display: none;
  align-items: center;
  gap: 5px;
  background: rgba(37, 99, 235, 0.94);
  color: #FFFFFF;
  border: 1px solid rgba(191, 219, 254, 0.8);
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 12px;
  font-weight: 700;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.4);
}

.pv-media-wrap.is-selected .pv-selected-badge {
  display: inline-flex;
}

.pv-nav {
  position: absolute;
  top: 50%;
  transform: translateY(-50%);
  width: 44px;
  height: 44px;
  border-radius: 999px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  background: rgba(20, 20, 24, 0.55);
  color: rgba(255, 255, 255, 0.88);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  z-index: 3;
  backdrop-filter: blur(8px);
  transition: background-color 0.15s ease, opacity 0.15s ease;
}

.pv-nav:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.22);
}

.pv-nav:disabled {
  opacity: 0.22;
  cursor: default;
}

.pv-nav-prev {
  left: 14px;
}

.pv-nav-next {
  right: 14px;
}

.pv-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 12px 20px;
  background: rgba(16, 16, 20, 0.88);
  border-top: 1px solid rgba(255, 255, 255, 0.12);
  backdrop-filter: blur(14px);
  z-index: 3;
}

.pv-footer-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.pv-counter {
  font-size: 14px;
  font-weight: 700;
  color: #F8FAFC;
  background: rgba(255, 255, 255, 0.12);
  padding: 4px 12px;
  border-radius: 999px;
}

.pv-kbd-hint {
  font-size: 12px;
  color: #94A3B8;
}

.pv-footer-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.pv-selected-count {
  font-size: 14px;
  font-weight: 600;
  color: #E2E8F0;
}

.pv-cta-btn {
  border: none;
  background: #2563EB;
  color: #FFFFFF;
  border-radius: 999px;
  padding: 9px 18px;
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
  transition: background-color 0.15s ease, opacity 0.15s ease, transform 0.1s ease;
}

.pv-cta-btn:hover:not(:disabled) {
  background: #1D4ED8;
}

.pv-cta-btn:active:not(:disabled) {
  transform: scale(0.98);
}

.pv-cta-btn:disabled {
  background: #475569;
  color: #CBD5E1;
  opacity: 0.65;
  cursor: not-allowed;
}

@media (max-width: 640px) {
  .pv-stage {
    padding: 6px 10px;
  }
  .pv-nav {
    width: 36px;
    height: 36px;
    opacity: 0.7;
  }
  .pv-nav-prev {
    left: 6px;
  }
  .pv-nav-next {
    right: 6px;
  }
  .pv-kbd-hint {
    display: none;
  }
  .pv-footer {
    padding: 10px 14px;
  }
}
"""

_VIEWER_JS = """
export default function(component) {
  const { data, parentElement, setTriggerValue } = component;
  const photos = Array.isArray(data?.photos) ? data.photos : [];
  if (photos.length === 0) {
    return () => {};
  }

  let currentIndex = Math.max(0, Math.min(Number(data?.initial_index || 0), photos.length - 1));
  const readOnly = Boolean(data?.read_only);
  const selectedSet = new Set((data?.selected_ids || []).map((v) => Number(v)));

  const backdrop = parentElement.querySelector(".pv-backdrop");
  const closeBtn = parentElement.querySelector('[data-role="close"]');
  const toggleBtn = parentElement.querySelector('[data-role="toggle-select"]');
  const checkIcon = parentElement.querySelector('[data-role="check-icon"]');
  const selectLabel = parentElement.querySelector('[data-role="select-label"]');
  const prevBtn = parentElement.querySelector('[data-role="prev"]');
  const nextBtn = parentElement.querySelector('[data-role="next"]');
  const stage = parentElement.querySelector('[data-role="stage"]');
  const mediaWrap = parentElement.querySelector('[data-role="media-wrap"]');
  const imgEl = parentElement.querySelector('[data-role="img"]');
  const filenameEl = parentElement.querySelector('[data-role="filename"]');
  const submetaEl = parentElement.querySelector('[data-role="submeta"]');
  const counterEl = parentElement.querySelector('[data-role="counter"]');
  const selectedCountEl = parentElement.querySelector('[data-role="selected-count"]');
  const createBtn = parentElement.querySelector('[data-role="create-collage"]');

  if (readOnly) {
    toggleBtn.style.display = "none";
    selectedCountEl.style.display = "none";
    createBtn.style.display = "none";
  }

  const htmlEl = document.documentElement;
  const bodyEl = document.body;
  const prevHtmlOverflow = htmlEl.style.overflow;
  const prevBodyOverflow = bodyEl.style.overflow;
  const prevHtmlOverscroll = htmlEl.style.overscrollBehavior;
  const prevBodyOverscroll = bodyEl.style.overscrollBehavior;

  htmlEl.style.overflow = "hidden";
  bodyEl.style.overflow = "hidden";
  htmlEl.style.overscrollBehavior = "contain";
  bodyEl.style.overscrollBehavior = "contain";

  let cleaned = false;
  let closedSent = false;

  function render() {
    const ph = photos[currentIndex];
    if (!ph) return;
    const isSelected = selectedSet.has(Number(ph.id));

    imgEl.src = ph.src || "";
    imgEl.alt = ph.filename || "";
    filenameEl.textContent = ph.filename || "";
    submetaEl.textContent = ph.meta || "";
    counterEl.textContent = `${currentIndex + 1} / ${photos.length}`;

    prevBtn.disabled = currentIndex <= 0;
    nextBtn.disabled = currentIndex >= photos.length - 1;

    toggleBtn.classList.toggle("is-selected", isSelected);
    toggleBtn.setAttribute("aria-pressed", isSelected ? "true" : "false");
    mediaWrap.classList.toggle("is-selected", isSelected);
    selectLabel.textContent = isSelected ? "選択済み" : "選択";
    checkIcon.innerHTML = isSelected
      ? '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg>'
      : "";

    const count = selectedSet.size;
    selectedCountEl.textContent = `選択中: ${count}枚`;
    createBtn.disabled = count === 0;
    createBtn.textContent = count > 0 ? `コラージュを作成 (${count}枚)` : "コラージュを作成";
  }

  function animateStep(direction) {
    mediaWrap.style.transition = "none";
    mediaWrap.style.transform = `translateX(${direction * 28}px)`;
    mediaWrap.style.opacity = "0.55";
    requestAnimationFrame(() => {
      mediaWrap.style.transition = "transform 0.18s ease, opacity 0.18s ease";
      mediaWrap.style.transform = "translateX(0)";
      mediaWrap.style.opacity = "1";
    });
  }

  function goPrev() {
    if (currentIndex > 0) {
      currentIndex -= 1;
      render();
      animateStep(-1);
    }
  }

  function goNext() {
    if (currentIndex < photos.length - 1) {
      currentIndex += 1;
      render();
      animateStep(1);
    }
  }

  function toggleCurrent() {
    const ph = photos[currentIndex];
    if (!ph) return;
    const pid = Number(ph.id);
    if (selectedSet.has(pid)) {
      selectedSet.delete(pid);
    } else {
      selectedSet.add(pid);
    }
    render();
  }

  function cleanup() {
    if (cleaned) return;
    cleaned = true;
    window.removeEventListener("keydown", onKeyDown, true);
    htmlEl.style.overflow = prevHtmlOverflow;
    bodyEl.style.overflow = prevBodyOverflow;
    htmlEl.style.overscrollBehavior = prevHtmlOverscroll;
    bodyEl.style.overscrollBehavior = prevBodyOverscroll;
  }

  function emitAction(actionName) {
    if (closedSent) return;
    closedSent = true;
    cleanup();
    if (backdrop) {
      backdrop.style.display = "none";
    }
    setTriggerValue("action", {
      type: actionName,
      selected_ids: Array.from(selectedSet),
      current_index: currentIndex,
      nonce: Date.now(),
    });
  }

  function onKeyDown(e) {
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      e.stopPropagation();
      goPrev();
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      e.stopPropagation();
      goNext();
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      emitAction("close");
    }
  }

  window.addEventListener("keydown", onKeyDown, true);

  closeBtn.addEventListener("click", () => emitAction("close"));
  toggleBtn.addEventListener("click", toggleCurrent);
  prevBtn.addEventListener("click", goPrev);
  nextBtn.addEventListener("click", goNext);
  createBtn.addEventListener("click", () => {
    if (selectedSet.size > 0) {
      emitAction("create_collage");
    }
  });

  // Touch swipe & horizontal drag handling
  let touchStartX = 0;
  let touchStartY = 0;
  let isTrackingSwipe = false;
  let deltaX = 0;

  stage.addEventListener(
    "touchstart",
    (e) => {
      if (e.touches.length !== 1) return;
      touchStartX = e.touches[0].clientX;
      touchStartY = e.touches[0].clientY;
      deltaX = 0;
      isTrackingSwipe = true;
      mediaWrap.style.transition = "none";
    },
    { passive: true }
  );

  stage.addEventListener(
    "touchmove",
    (e) => {
      if (!isTrackingSwipe || e.touches.length !== 1) return;
      const dx = e.touches[0].clientX - touchStartX;
      const dy = e.touches[0].clientY - touchStartY;
      if (Math.abs(dx) > Math.abs(dy) && Math.abs(dx) > 8) {
        deltaX = dx;
        mediaWrap.style.transform = `translateX(${dx * 0.45}px)`;
      }
    },
    { passive: true }
  );

  stage.addEventListener(
    "touchend",
    () => {
      if (!isTrackingSwipe) return;
      isTrackingSwipe = false;
      const threshold = 48;
      if (deltaX <= -threshold && currentIndex < photos.length - 1) {
        currentIndex += 1;
        render();
        animateStep(1);
      } else if (deltaX >= threshold && currentIndex > 0) {
        currentIndex -= 1;
        render();
        animateStep(-1);
      } else {
        mediaWrap.style.transition = "transform 0.16s ease";
        mediaWrap.style.transform = "translateX(0)";
      }
      deltaX = 0;
    },
    { passive: true }
  );

  render();

  return cleanup;
}
"""

_SCROLL_JS = """
export default function(component) {
  const { data } = component;
  const targetId = data?.target_id;
  if (!targetId) return;
  requestAnimationFrame(() => {
    const el = document.getElementById(targetId);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });
}
"""

_viewer_component = st.components.v2.component(
    "yurutabi_fullscreen_photo_viewer",
    html=_VIEWER_HTML,
    css=_VIEWER_CSS,
    js=_VIEWER_JS,
    isolate_styles=True,
)

_scroll_component = st.components.v2.component(
    "yurutabi_scroll_to_anchor",
    js=_SCROLL_JS,
    isolate_styles=False,
)


def render_fullscreen_photo_viewer(
    *,
    trip_id: int,
    photos_payload: list[dict[str, Any]],
    initial_index: int,
    selected_ids: list[int],
    open_nonce: int,
    read_only: bool = False,
    viewer_id: str = "photos",
) -> dict[str, Any] | None:
    """Mount the fullscreen photo viewer and return action event when closed or transitioning."""
    result = _viewer_component(
        key=f"fullscreen_{viewer_id}_viewer_{trip_id}_{open_nonce}",
        data={
            "photos": photos_payload,
            "initial_index": initial_index,
            "selected_ids": selected_ids,
            "read_only": read_only,
        },
        on_action_change=lambda: None,
    )
    action = getattr(result, "action", None)
    return action if isinstance(action, dict) else None


def scroll_to_collage_anchor(trip_id: int, nonce: int = 0) -> None:
    """Smoothly scroll the main document to the collage section anchor."""
    _scroll_component(
        key=f"scroll_collage_{trip_id}_{nonce}",
        data={"target_id": f"collage-section-{trip_id}"},
    )
